# Alembic 执行 MySQL 多语句 SQL 的注意事项

MySQL 开启 `CLIENT.MULTI_STATEMENTS` 后，单次 `cursor.execute()` 可以发送多条 SQL。但在 Alembic 迁移脚本中，不要用 `op.execute()` 执行分号拼接的多语句 SQL：

```python
op.execute("""
INSERT INTO t1 VALUES (...);
BROKEN SQL;
""")
```

**原因**：MySQL 配合 PyMySQL 执行多语句会返回多个结果集，而 `op.execute()` 底层不会遍历后续结果集。因此后续语句报错时不会在当前 `op.execute()` 立即抛出，可能延迟到连接清理或下次复用时才暴露。

**推荐做法**：拆成单条依次执行：

```python
for stmt in stmts:
    op.execute(stmt)
```

若必须一次执行多条语句，改用原生 PyMySQL 游标并放在 `with` 块中：

```python
with op.get_bind().connection.cursor() as cursor:
    cursor.execute(sql)
```

退出 `with` 块时，PyMySQL 游标的 `close()` 会排空剩余结果集，从而在清理阶段及时抛出后续语句的错误。

使用 ORM `Session` 时，`session.flush()` 发出的只是单语句或批量执行（`executemany` / batching），并非分号拼接的多语句 SQL：

```python
SessionMaker = sessionmaker(bind=op.get_bind())

with SessionMaker() as session:
    session.add(obj)
    session.flush()
```

这类迁移能正常报错，并非 `flush()` 有额外的结果集清理逻辑，而是它本身不走分号拼接的多语句。`flush()` 的作用只是触发 ORM 发送 SQL，以便获取自增主键并提前暴露约束错误。

PostgreSQL 配合 `psycopg` 不受此影响：`psycopg` 会在 `execute()` 内部处理完整个多语句流程，后续语句的错误会立即抛出。
