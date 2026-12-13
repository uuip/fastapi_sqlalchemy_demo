import ast
from pathlib import Path
from typing import get_type_hints

from app.schemas.account import AccountSchema
from app.schemas.pagination import CursorPage, OffsetPage
from app.schemas.user import UserOut
from app.services.user import list_users, query_users

PACKAGE = Path(__file__).resolve().parents[2] / "app"


def test_only_aggregate_router_imports_endpoints():
    paths = [PACKAGE / "main.py", *PACKAGE.glob("services/*.py")]
    admin_module = PACKAGE / "admin.py"
    if admin_module.exists():
        paths.append(admin_module)
    for path in paths:
        allowed = {"app.api.api_router"} if path == PACKAGE / "main.py" else set()
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            else:
                continue
            assert all(
                name in allowed or (name != "app.api" and not name.startswith("app.api.")) for name in names
            ), path


def test_pagination_return_types_resolve_to_public_schemas():
    assert get_type_hints(list_users)["return"] == OffsetPage[UserOut]
    assert get_type_hints(query_users)["return"] == CursorPage[AccountSchema]
