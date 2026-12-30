# PostgreSQL 迁移

在项目根目录配置 `DB_URL` 即可执行迁移（启动 API 还需 `SECRET_KEY`，参见[启动说明](../README.md)）。当前数据库结构由已提交的迁移脚本定义。

## 初始化与升级

```sh
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

- [ensure_db](ensure_db.py) 会连接 `postgres` 维护库检查目标库是否存在，缺库时需具备建库权限；若目标库和 schema 均已存在，可跳过这一步。
- 默认使用连接的默认 schema。如需指定，在连接串末尾加上 `?options=-c%20search_path%3Dteam`（仅支持单个未加引号的普通标识符，`team,public` 这类列表会在建表前被拒绝；首次自动创建 schema 需相应权限）。
- 迁移 `1bce9db6e1e5` 将 `user.age`（原 `energy`）从 `BIGINT` 改为 `INTEGER`。若存量数据超出 `-2147483648`～`2147483647` 范围，迁移会失败并回滚。
- `upgrade head` 负责建表或升级表结构，`check` 用于校验模型差异（含外键）。迁移完成后，可运行 `uv run python -m tests.adduser` 创建示例账号（需配置 `SECRET_KEY`）。


## 修改模型

先确认开发库已升级到最新版本，再改动模型。新增模型须在 [app/models/__init__.py](../app/models/__init__.py) 中显式导入，否则 Alembic 无法识别新表。生成迁移脚本后，务必核对升级与回退逻辑：

```sh
uv run alembic revision --autogenerate -m "describe the model change"
uv run alembic upgrade head
uv run alembic check
```

[迁移环境](env.py) 会加载全部模型并使用同步 `psycopg` 驱动。应用、迁移及集成测试均以 PostgreSQL 为准；独立建库工具中的 MySQL 分支需额外安装 PyMySQL，[多语句笔记](mysql-sqlalchemy-multistatement-notes.md)仅供参考。
