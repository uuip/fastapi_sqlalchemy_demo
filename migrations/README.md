# PostgreSQL 迁移

在项目根目录配置 `DB_URL` 即可执行迁移。启动 API 时还需配置 `SECRET_KEY`，参见[启动说明](../README.md)。已提交的迁移定义当前数据库结构。

## 新建或升级

```sh
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

- [ensure_db](ensure_db.py) 会连接 `postgres` 维护库检查数据库。缺库时需要建库权限。已有目标库和 schema 可跳过这一步。
- 默认使用连接的默认 schema。要指定 schema，在 URL 中加入 `?options=-c%20search_path%3Dteam`。只支持单个未加引号的普通标识符，`team,public` 等列表会在建表前被拒绝。首次自动创建 schema 需要相应权限。
- `1bce9db6e1e5` 将 `user.age`（旧字段 `energy`）从 `BIGINT` 改为 `INTEGER`。已有值超出 -2147483648 到 2147483647 时，迁移会失败并回滚。
- `upgrade head` 负责建表或升级旧表。`check` 检查模型差异，包括外键。可用 `uv run python -m tests.adduser` 在已迁移的库中创建一个示例账户，创建账户需要配置 `SECRET_KEY`。

### 清理旧开发库的非负约束

仅在执行过带非负约束的开发版迁移时，在目标 schema 执行一次以下 SQL。Alembic 不会重复执行相同版本号的迁移。新建数据库可跳过。

```sql
ALTER TABLE book DROP CONSTRAINT IF EXISTS book_pages_non_negative_check;
ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_age_non_negative_check;
```

## 修改模型

确认开发库已升级到当前版本，然后修改模型。新增模型时，在 [app/models/__init__.py](../app/models/__init__.py) 显式导入，确保 Alembic 能识别新表。生成迁移后审阅升级和回退操作。

```sh
uv run alembic revision --autogenerate -m "describe the model change"
uv run alembic upgrade head
uv run alembic check
```

[迁移环境](env.py) 加载模型，使用同步 psycopg 驱动。应用、迁移和集成测试以 PostgreSQL 为准。独立建库工具中的 MySQL 分支另需 PyMySQL，[多语句笔记](mysql-sqlalchemy-multistatement-notes.md) 仅作参考。
