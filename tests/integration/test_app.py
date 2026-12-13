from pathlib import Path

import yaml
from sqlalchemy import text


def test_kubernetes_probes_use_health():
    path = Path(__file__).resolve().parents[2] / "k8s" / "deployment.yaml"
    container = yaml.safe_load(path.read_text())["spec"]["template"]["spec"]["containers"][0]
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert container[probe]["httpGet"]["path"] == "/health"


async def test_health_endpoint_supports_get_and_post(client):
    get_rsp = await client.get("/health")
    post_rsp = await client.post("/health")

    assert get_rsp.status_code == 200
    assert get_rsp.json() == {"ok": True}
    assert post_rsp.status_code == 200
    assert post_rsp.json() == {"ok": True}


async def test_openapi_schema_includes_main_demo_routes(client):
    rsp = await client.get("/openapi.json")

    assert rsp.status_code == 200
    paths = rsp.json()["paths"]
    assert "/health" in paths
    assert "/token" in paths
    assert "/account/add" in paths
    assert "/example/query-params" in paths


async def test_create_app_can_disable_openapi_schema():
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    test_app = create_app(openapi_url=None, include_admin=False)

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as c:
        rsp = await c.get("/openapi.json")
        assert (await c.get("/admin/login")).status_code == 404

    assert rsp.status_code == 404


async def test_openapi_documents_recent_demo_routes_accurately(client):
    rsp = await client.get("/openapi.json")

    assert rsp.status_code == 200
    schema = rsp.json()
    token_schema = schema["paths"]["/token"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    csv_responses = schema["paths"]["/stream/csv"]["get"]["responses"]["200"]["content"]

    assert token_schema["$ref"].endswith("/LoginRequest")
    assert "text/csv" in csv_responses


async def test_openapi_matches_file_and_account_response_types(client):
    schema = (await client.get("/openapi.json")).json()
    paths = schema["paths"]
    files = paths["/files/download/{filename}"]["get"]["responses"]
    assert "text/plain" in files["200"]["content"]
    assert "application/json" not in files["200"]["content"]
    assert set(files["404"]["content"]) == {"application/json"}

    models = schema["components"]["schemas"]
    for path, keys in (("/account/add", {"id"}), ("/account/update", {"id", "operator"})):
        success = paths[path]["post"]["responses"]["200"]["content"]["application/json"]
        wrapper = models[success["schema"]["$ref"].split("/")[-1]]
        data = wrapper["properties"]["data"]["anyOf"][0]
        assert set(models[data["$ref"].split("/")[-1]]["required"]) == keys

    patch = models["UserPatch"]
    assert not patch.get("required")
    for name, expected in (("username", "string"), ("password", "string"), ("energy", "integer")):
        assert patch["properties"][name]["type"] == expected

    for path, method in (("/users", "post"), ("/users/{user_id}", "put"), ("/users/{user_id}", "patch")):
        assert "409" in paths[path][method]["responses"]


async def test_health_does_not_require_the_user_table(client, db_session):
    # Hide the application tables for this transaction only.
    await db_session.execute(text("SET LOCAL search_path = pg_catalog"))
    live = await client.get("/health")
    assert live.status_code == 200
    assert live.json() == {"ok": True}
