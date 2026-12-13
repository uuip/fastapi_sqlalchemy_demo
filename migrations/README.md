# PostgreSQL 迁移

在项目根目录准备 `DB_URL` 和 `SECRET_KEY`，参见[启动说明](../README.md)。已提交的迁移定义当前数据库结构。

## 新建或升级

```sh
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

- [ensure_db](ensure_db.py) 会连接 `postgres` 维护库检查数据库。缺库时需要建库权限。已有目标库和 schema 可跳过这一步。
- 默认使用连接的默认 schema。要指定 schema，在 URL 中加入 `?options=-c%20search_path%3Dteam`。只支持单个未加引号的普通标识符，`team,public` 等列表会在建表前被拒绝。首次自动创建 schema 需要相应权限。
- `upgrade head` 负责建表或升级旧表。`check` 检查模型差异，包括外键。可用 `uv run python -m tests.adduser` 在已迁移的库中创建一个示例账户。

## 修改模型

确认开发库已升级到当前版本，然后修改模型，在开发库生成迁移并审阅升级和回退操作。

```sh
uv run alembic revision --autogenerate -m "describe the model change"
uv run alembic upgrade head
uv run alembic check
```

[迁移环境](env.py) 加载模型，使用同步 psycopg 驱动。应用、迁移和集成测试以 PostgreSQL 为准。独立建库工具中的 MySQL 分支另需 PyMySQL，[多语句笔记](mysql-sqlalchemy-multistatement-notes.md) 仅作参考。
