from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import yaml

from app.core import db
from app.factory import create_app, wrap_cors


async def test_lifespan_disposes_engine_after_normal_shutdown(monkeypatch):
    engine = AsyncMock()
    monkeypatch.setattr(db, "engine", engine)
    app = create_app(include_admin=False)
    async with app.router.lifespan_context(app):
        engine.dispose.assert_not_awaited()
    engine.dispose.assert_awaited_once_with()


async def test_lifespan_disposes_engine_and_propagates_failure(monkeypatch):
    engine = AsyncMock()
    monkeypatch.setattr(db, "engine", engine)
    app = create_app(include_admin=False)
    with pytest.raises(RuntimeError, match="shutdown failure"):
        async with app.router.lifespan_context(app):
            raise RuntimeError("shutdown failure")
    engine.dispose.assert_awaited_once_with()


def test_kubernetes_readiness_probe_uses_health():
    path = Path(__file__).resolve().parents[2] / "k8s" / "deployment.yaml"
    container = yaml.safe_load(path.read_text(encoding="utf-8"))["spec"]["template"]["spec"]["containers"][0]
    probe = container["readinessProbe"]["httpGet"]
    assert probe["path"] == "/health"
    assert probe["port"] == container["ports"][0]["containerPort"] == 8000


def test_kubernetes_migration_uses_backend_image_and_database():
    root = Path(__file__).resolve().parents[2] / "k8s"
    backend = yaml.safe_load((root / "deployment.yaml").read_text(encoding="utf-8"))
    job = yaml.safe_load((root / "migration.yaml").read_text(encoding="utf-8"))
    assert job["apiVersion"] == "batch/v1"
    assert job["kind"] == "Job"
    assert job["metadata"]["name"] == "backend-migration"
    assert job["metadata"]["namespace"] == backend["metadata"]["namespace"]
    assert job["spec"]["backoffLimit"] == 0
    pod = job["spec"]["template"]["spec"]
    assert pod["restartPolicy"] == "Never"
    (migration,) = pod["containers"]
    api = backend["spec"]["template"]["spec"]["containers"][0]
    assert migration["image"] == api["image"]
    assert migration["env"] == [next(var for var in api["env"] if var["name"] == "DB_URL")]
    assert migration["command"] == ["sh", "-c", "python -m migrations.ensure_db && alembic upgrade head"]


def test_only_kubernetes_enables_telemetry():
    root = Path(__file__).resolve().parents[2]
    assert "OTEL_" not in (root / ".env.example").read_text(encoding="utf-8")
    backend = yaml.safe_load((root / "k8s/deployment.yaml").read_text(encoding="utf-8"))
    container = backend["spec"]["template"]["spec"]["containers"][0]
    assert container["command"][0] == "opentelemetry-instrument"
    assert "--no-access-log" not in container["args"]
    env = {var["name"]: var["value"] for var in container["env"] if var["name"].startswith("OTEL_")}
    assert env["OTEL_PYTHON_LOG_HANDLER_LEVEL"] == "error"
    assert env["OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE"] == "delta"

    manifests = (root / "k8s/otel-collector.yaml").read_text(encoding="utf-8")
    resources = {r["kind"]: r for r in yaml.safe_load_all(manifests)}
    pod = resources["Deployment"]["spec"]["template"]["spec"]
    service = resources["Service"]
    port = service["spec"]["ports"][0]
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == f"http://{service['metadata']['name']}:{port['port']}"
    target_port = port.get("targetPort", port["port"])
    assert target_port == 4318
    collector_container = pod["containers"][0]
    assert collector_container["readinessProbe"]["periodSeconds"] == 300
    probe = collector_container["readinessProbe"].get("exec")
    assert probe, "TCP alone cannot detect a read-only collector volume"
    script = probe["command"][-1]
    assert f"nc -z 127.0.0.1 {target_port}" in script
    data = next(m for m in collector_container["volumeMounts"] if m["name"] == "data")
    assert data["mountPath"] == collector_container["workingDir"] == "/data"
    assert "mktemp /data/" in script
    assert "conv=fsync" in script
    config = resources["ConfigMap"]
    assert any(v.get("configMap", {}).get("name") == config["metadata"]["name"] for v in pod["volumes"])
    collector = yaml.safe_load(config["data"]["otel-collector.yaml"])
    assert collector["receivers"]["otlp"]["protocols"]["http"]["endpoint"] == "0.0.0.0:4318"
    assert "file/logs" in collector["service"]["pipelines"]["logs"]["exporters"]


def test_collector_uses_one_mounted_pattern_for_log_bodies_and_attributes():
    path = Path(__file__).resolve().parents[2] / "k8s" / "otel-collector.yaml"
    resources = {r["kind"]: r for r in yaml.safe_load_all(path.read_text(encoding="utf-8"))}
    pod = resources["Deployment"]["spec"]["template"]["spec"]
    config = resources["ConfigMap"]
    volume = next(v for v in pod["volumes"] if v.get("configMap", {}).get("name") == config["metadata"]["name"])
    mount = next(m for m in pod["containers"][0]["volumeMounts"] if m["name"] == volume["name"])
    pattern = config["data"]["credentials.pattern"]
    assert pattern
    assert pattern == pattern.strip()
    reference = "${file:" + mount["mountPath"] + "/credentials.pattern}"
    collector = yaml.safe_load(config["data"]["otel-collector.yaml"])
    statements = collector["processors"]["transform"]["log_statements"]
    for target in ("log.body", "log.attributes"):
        assert any(target in stmt and reference in stmt for stmt in statements)


def test_collector_retention_fits_the_shared_volume():
    path = Path(__file__).resolve().parents[2] / "k8s/otel-collector.yaml"
    resources = {r["kind"]: r for r in yaml.safe_load_all(path.read_text(encoding="utf-8"))}
    collector = yaml.safe_load(resources["ConfigMap"]["data"]["otel-collector.yaml"])
    assert resources["PersistentVolumeClaim"]["spec"]["resources"]["requests"]["storage"] == "2Gi"
    total_mib = 0
    for signal in ("traces", "metrics", "logs"):
        rotation = collector["exporters"][f"file/{signal}"]["rotation"]
        assert rotation["max_days"] == 14
        assert rotation["max_backups"] > 0
        total_mib += rotation["max_megabytes"] * (rotation["max_backups"] + 1)
    assert total_mib == 2 * 1024 - 128  # Leave 128 MiB free for log rotation and disk overhead.


async def test_health_endpoint_supports_get_only(client):
    get_rsp = await client.get("/health")
    post_rsp = await client.post("/health")

    assert get_rsp.status_code == 200
    assert get_rsp.json() == {"ok": True}
    assert post_rsp.status_code == 405


async def test_openapi_schema_includes_main_demo_routes(client):
    rsp = await client.get("/openapi.json")

    assert rsp.status_code == 200
    paths = rsp.json()["paths"]
    assert "/health" in paths
    assert "/token" in paths
    assert {path for path in paths if path.startswith("/book")} == {
        "/books",
        "/books/{book_id}",
        "/book/add",
        "/book/update",
        "/book/q",
        "/book/{id}",
    }
    assert not any(path.startswith(("/users", "/account")) for path in paths)
    assert set(rsp.json()["components"]["schemas"]["LoginRequest"]["properties"]) == {"username", "password"}


async def test_create_app_can_disable_openapi_schema(test_settings):
    from httpx import ASGITransport, AsyncClient

    test_settings.openapi_url = None
    test_app = create_app(include_admin=False)

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as c:
        rsp = await c.get("/openapi.json")
        assert (await c.get("/admin/login")).status_code == 404

    assert rsp.status_code == 404


async def test_openapi_documents_login_request(client):
    rsp = await client.get("/openapi.json")

    assert rsp.status_code == 200
    schema = rsp.json()
    token_schema = schema["paths"]["/token"]["post"]["requestBody"]["content"]["application/json"]["schema"]

    assert token_schema["$ref"].endswith("/LoginRequest")


async def test_openapi_matches_book_response_types(client):
    schema = (await client.get("/openapi.json")).json()
    paths = schema["paths"]
    models = schema["components"]["schemas"]
    for path, keys in (("/book/add", {"id"}), ("/book/update", {"id", "operator"})):
        success = paths[path]["post"]["responses"]["200"]["content"]["application/json"]
        wrapper = models[success["schema"]["$ref"].split("/")[-1]]
        data = wrapper["properties"]["data"]["anyOf"][0]
        assert set(models[data["$ref"].split("/")[-1]]["required"]) == keys

    patch = models["BookPatch"]
    assert not patch.get("required")
    for name, expected in (("book_no", "string"), ("title", "string"), ("pages", "integer")):
        assert patch["properties"][name]["type"] == expected
    assert patch["properties"]["pages"]["minimum"] == 0

    book_out = models["BookOut"]
    assert {"id", "book_no", "title", "pages", "created_at", "updated_at"} <= set(book_out["required"])

    books_list_ref = paths["/books"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    books_list_model = models[books_list_ref.split("/")[-1]]
    assert set(books_list_model["properties"]) == {"page", "size", "total", "data"}

    assert "BookCursorPage" not in models
    book_query_ref = paths["/book/q"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    book_query_wrapper = models[book_query_ref.split("/")[-1]]
    assert set(book_query_wrapper["properties"]) == {"code", "msg", "data"}
    book_query_page_ref = book_query_wrapper["properties"]["data"]["anyOf"][0]["$ref"]
    book_query_page = models[book_query_page_ref.split("/")[-1]]
    assert set(book_query_page["properties"]) == {"size", "next_cursor", "has_more", "data"}

    book_id_param = paths["/books/{book_id}"]["get"]["parameters"][0]
    assert book_id_param["name"] == "book_id"
    assert book_id_param["schema"]["exclusiveMinimum"] == 0

    for path, method in (
        ("/books", "post"),
        ("/books/{book_id}", "put"),
        ("/books/{book_id}", "patch"),
        ("/book/add", "post"),
    ):
        assert "409" in paths[path][method]["responses"]
        assert "401" in paths[path][method]["responses"]


async def test_factory_respects_configured_origins_and_openapi_url(test_settings):
    from httpx import ASGITransport, AsyncClient

    test_settings.cors_origins = ["https://allowed.example"]
    test_settings.openapi_url = "/schema"
    app = wrap_cors(create_app(include_admin=False))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        allowed = await client.get("/schema", headers={"Origin": "https://allowed.example"})
        assert "/health" in allowed.json()["paths"]
        assert allowed.headers["access-control-allow-origin"] == "https://allowed.example"
        denied = await client.get("/health", headers={"Origin": "https://other.example"})
        assert "access-control-allow-origin" not in denied.headers
