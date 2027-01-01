# Alembic 执行 MySQL 多语句 SQL 注意事项

> 本项目默认使用 PostgreSQL。本笔记仅作 MySQL + PyMySQL 场景下的避坑参考。

---

## 问题现象

MySQL 开启 `CLIENT.MULTI_STATEMENTS` 后，单次 `cursor.execute()` 支持分号拼接的多条 SQL。

但在 Alembic 迁移脚本中，**不要用 `op.execute()` 执行多语句 SQL**：

```python
op.execute("""
INSERT INTO t1 VALUES (...);
BROKEN SQL;
""")
```

**原因**：

- MySQL + PyMySQL 执行多语句会返回多个结果集。
- `op.execute()` 底层不会遍历后续结果集。
- 后续语句出错时不会立刻抛出，往往延迟到连接关闭或下次复用时才暴露。

---

## 正确写法

### 1. 拆成单条执行（推荐）

```python
for stmt in stmts:
    op.execute(stmt)
```

### 2. 必须单次发送多语句时，用原生游标

```python
with op.get_bind().connection.cursor() as cursor:
    cursor.execute(sql)
```

退出 `with` 块时，PyMySQL 游标的 `close()` 会排空剩余结果集，及时抛出后续语句错误。

---

## 与 ORM `flush()` 及 PostgreSQL 的区别

| 场景 | 是否走分号多语句 | 报错是否立即抛出 | 说明 |
|---|---|---|---|
| MySQL + `op.execute("A; B;")` | 是 | 否（延迟暴露） | 不遍历后续结果集，禁止这样写 |
| MySQL + 原生游标 `with cursor` | 是 | 是（退出 `with` 时） | `close()` 会排空剩余结果集 |
| MySQL + ORM `session.flush()` | 否 | 是 | 走单语句或 `executemany`，与多语句无关 |
| PostgreSQL + `psycopg` | 是 | 是 | `psycopg` 在 `execute()` 内处理完整个流程 |

ORM 示例（仅触发发送 SQL 以拿自增主键、提前暴露约束错误）：

```python
SessionMaker = sessionmaker(bind=op.get_bind())

with SessionMaker() as session:
    session.add(obj)
    session.flush()
```
