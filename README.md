# FastAPI + SQLAlchemy 示例

用同一张 PostgreSQL `user` 表对照两种接口写法。`/users` 展示 REST、偏移分页和路由认证，`/account` 展示统一响应、游标分页和当前用户注入。登录示例只验证身份，未实现角色或资源归属规则。

## 启动

准备 Python 3.14 或 3.15、uv 和 PostgreSQL。从项目根目录运行。首次使用时生成 `.env`，已有文件请保留并检查 `DB_URL`、`SECRET_KEY`。

```sh
if [ ! -e .env ]; then
  cp .env.example .env
  printf 'SECRET_KEY=%s\n' "$(openssl rand -hex 32)" >> .env
fi
```

将 `.env` 中的示例连接地址换成实际地址。已有数据库可跳过建库命令，建库权限和 schema 约束见[迁移说明](migrations/README.md)。

```sh
uv sync --locked
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

打开 [Swagger UI](http://127.0.0.1:8000/docs)。访问 [`/health`](app/main.py) 检查应用是否能响应请求。设置 `OPENAPI_URL=` 可关闭 OpenAPI 和文档。

## 可选的 SQLAdmin 后台

默认安装只运行基础 API。需要后台时，用 `admin` 组启动同一个应用。

```sh
uv run --locked --group admin uvicorn app.main:app --reload
```

安装了后台依赖且保留 `app/admin.py` 时，应用自动挂载 [管理后台](http://127.0.0.1:8000/admin/)。停服后执行 `uv sync --locked` 并按默认命令重启，可移除后台依赖。也可以直接移走 `app/admin.py`，重启后后台路径返回 404，基础 API 仍可用。

## 创建、登录、修改和回读

另开一个终端，使用 curl 和 jq。以下示例在新库中执行一次，重复创建同名用户会返回 409。

```sh
base=http://127.0.0.1:8000
body='{"username":"alice","password":"example-password"}'
id=$(curl -fsS --json "$body" "$base/users" | jq -er '.id')
token=$(curl -fsS --json "$body" "$base/token" | jq -er '.data.access_token')
curl -fsS -X PATCH -H "Authorization: Bearer $token" --json '{"energy":42}' "$base/users/$id"
curl -fsS "$base/account/$id" | jq '.data'
```

最后一条请求应返回 `alice`、`energy=42` 和东八区时间。PATCH 只更新提交的字段，显式传入 `null` 返回 422。

## 时间处理

账户 API 和 PostgreSQL 会话使用 `Asia/Shanghai`，不依赖主机时区。

- ORM 将查出的时间转换为 `Asia/Shanghai`，[账户响应模型](app/schemas/account.py) 直接按 ISO 8601 输出。例如 `2025-12-31T16:30:00Z` 在账户详情和分页中都返回 `2026-01-01T00:30:00+08:00`。
- [ORM 映射](app/models/base.py) 要求直接写入的 `datetime` 带时区。账户创建和更新时间仍由数据库生成，列类型为 `TIMESTAMP(0) WITH TIME ZONE`。
- [连接设置](app/core/db.py) 在建连时指定东八区，保留 `DB_URL` 中的其他参数。JWT 到期时间仍按绝对时间计算。

## 日志

[日志配置](app/core/logging_config.py) 使用 Python 标准库，由 [logging.py](app/core/logging.py) 中的 `setup_logging()` 配置根日志，并可选通过 `unify_uvicorn_logging()` 将 Uvicorn 服务和访问日志并入同一格式。日志按 `Asia/Shanghai` 显示毫秒时间。默认级别为 `INFO`，可用 `LOG_LEVEL=DEBUG uv run uvicorn app.main:app` 启动调试日志。

在需要记录请求的路由上声明 `dependencies=[Depends(log_request)]`，见 [JSON 请求示例](app/api/param_examples.py)。依赖会在端点参数校验完成前运行，记录脱敏后的查询参数和 POST、PUT、PATCH 的 JSON 内容（超过 64 KiB 的请求体仅记录字节数）。表单和文件只记录非 JSON 标记。未启用 INFO 时跳过请求日志处理。

## 示例索引

| 用法 | 如何观察 | 源码 |
|---|---|---|
| REST、偏移分页 | `GET /users?page=1&size=10` 默认只查当前页，`total` 为 `null`。需要总数时取消 `OffsetPage.create()` 中的计数注释 | [路由](app/api/users.py) · [分页](app/schemas/pagination.py) |
| 游标、序列化 | `GET /account/q?energy=1&size=10` 用 `next_cursor` 继续查询，两种分页上限均为 200 | [分页依赖](app/deps.py) · [分页模型](app/schemas/pagination.py) · [序列化](app/schemas/account.py) |
| JWT、依赖注入 | 对照 `PATCH /users/{user_id}` 与 `POST /account/update` | [登录](app/services/auth.py) · [依赖](app/deps.py) |
| 异步事务 | 服务 `flush`，写路由 `commit`，依赖在异常时回滚 | [会话](app/core/db.py) · [持久化测试](tests/integration/test_committed_writes.py) |
| 参数与上传 | `POST /example/upload` 按顺序配对 `files` 和 `template_ids` | [示例](app/api/param_examples.py) |
| 文件与后台任务 | `GET /files/download/sample.txt` 下载附件，`POST /bg/send-email` 仅模拟发送 | [文件](app/api/files.py) · [后台任务](app/api/background.py) |
| 请求日志与异常 | `GET /account/q?energy=0` 演示 400，负数演示 422 | [logging](app/core/logging.py) · [异常处理](app/core/exception_handlers.py) |
| SQLAdmin（可选） | 使用上面创建的用户登录 `/admin/`，编辑时口令留空可保持原值 | [后台](app/admin.py) |

[应用入口](app/main.py) 中，`api` 是 FastAPI 实例，`app` 是最外层包了 CORS 的 ASGI 应用。错误响应遵循 [响应模型](app/schemas/response.py) 的 `code/msg/data` 约定。未处理异常记录堆栈并生成 500 响应后继续向服务器传播。

## 表单与流式响应

```sh
curl -fsS -d 'template_ids=101&template_ids=102' "$base/example/raw-form"
curl -fsS -H 'Content-Type: text/plain' --data-binary 'hello' "$base/example/raw-body"
curl -N "$base/stream/json-lines"
curl -N -H 'Last-Event-ID: 8' "$base/stream/sse"
curl -fsS "$base/stream/csv" | head -n 3
```

表单保留同名字段的全部值，文本按 UTF-8 解码。[流式示例](app/api/streaming.py) 依次演示逐行 JSON、从第 9 步续传的 SSE、带表头的 CSV。`Last-Event-ID` 接受 `0–10` 或 `final`（`final` 返回 204，越界或非法值返回 422）。

## 测试

单测不需要 `.env` 或数据库。集成测试还需要应用配置和一个**独立、已创建、可清空的 PostgreSQL 测试库**。运行时会删除测试库的模型表和迁移版本表。`TEST_DB_URL` 必须显式导出，库名必须与 `DB_URL` 不同。

```sh
uv run --locked --group test pytest tests/unit
export TEST_DB_URL='postgresql+psycopg://postgres:postgres@localhost:5432/project_test'
uv run --locked --group test pytest
```

未启用后台时只跳过 SQLAdmin 专属测试。保留后台源码并执行 `uv run --locked --group test --group admin pytest` 可运行全部测试。

## 容器

默认镜像只安装基础依赖。构建带后台的镜像时，在 [Dockerfile](Dockerfile) 的 `uv sync` 命令末尾加入 `--group admin`。

Compose 使用外部 PostgreSQL。API 和迁移服务共用 `DB_URL`，环境变量可覆盖 `.env`。从容器访问宿主机上的 PostgreSQL 时，使用容器可达的地址。迁移成功后 API 才启动。

```sh
DB_URL='postgresql+psycopg://postgres:postgres@host.docker.internal:5432/project' docker compose up --build
```

[Kubernetes 部署](k8s/README.md) 包含基础部署与开发代码挂载示例。
