# PostgreSQL 迁移说明

在项目根目录配置 `DB_URL` 即可执行迁移（启动 API 还需 `SECRET_KEY`，见[项目说明](../README.md)）。

数据库表结构统一由已提交的 Alembic 迁移脚本维护。

---

## 一、初始化与升级

```sh
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

各命令说明：

| 命令 | 作用 | 注意事项 |
|---|---|---|
| `migrations.ensure_db` | 检查并创建目标库与 schema | 连接 `postgres` 维护库，缺库时需建库权限；库已就绪可跳过 |
| `alembic upgrade head` | 执行建表与结构升级 | 幂等，已到最新不会重复执行 |
| `alembic current` | 查看当前迁移版本 | — |
| `alembic check` | 校验模型与数据库差异（含外键） | 无差异时退出码为 0 |

指定自定义 schema：

- 默认使用连接的默认 schema。
- 如需指定，在 `DB_URL` 末尾加 `?options=-c%20search_path%3Dteam`。
- 仅支持单个普通标识符（`team,public` 会被拒绝）；首次自动建 schema 需对应权限。

迁移完成后，可运行 `uv run python -m tests.adduser` 创建测试账号（需先配置 `SECRET_KEY`）。

---

## 二、修改模型与生成迁移

操作顺序：

1. 确认开发库已升级到最新（`alembic upgrade head`）。
2. 修改模型代码；**新增模型必须在 [app/models/\_\_init\_\_.py](../app/models/__init__.py) 显式导入**，否则 Alembic 检测不到。
3. 生成迁移脚本，并人工复核升级与回退逻辑：

```sh
uv run alembic revision --autogenerate -m "describe the model change"
uv run alembic upgrade head
uv run alembic check
```

> 说明：[env.py](env.py) 会加载全部模型并使用同步 `psycopg` 驱动。应用、迁移与集成测试均以 PostgreSQL 为准；[ensure_db.py](ensure_db.py) 中的 MySQL 分支需另装 PyMySQL，[多语句笔记](mysql-sqlalchemy-multistatement-notes.md) 仅供参考。
