# FastAPI + SQLAlchemy 示例

基于 FastAPI、异步 SQLAlchemy 和 PostgreSQL 的示例项目，围绕同一张 `book` 表演示两种常见接口风格：

- `/books`：标准 REST、偏移分页、路由级登录校验
- `/book`：统一响应包装、游标分页、依赖注入获取当前用户

登录统一走 `POST /token`。认证仅作基础示例，不含角色权限和资源归属控制。

## 快速开始

### 1. 环境准备

需预先安装 Python 3.14+、uv 和 PostgreSQL。以下命令均在项目根目录执行。

### 2. 配置环境变量

复制 `.env.example` 生成 `.env` 并追加随机 `SECRET_KEY`，再将 `DB_URL` 改为实际的 PostgreSQL 连接地址：

```sh
if [ ! -e .env ]; then
  cp .env.example .env
  printf 'SECRET_KEY=%s\n' "$(openssl rand -hex 32)" >> .env
fi
```

| 变量名 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `DB_URL` | 是 | — | PostgreSQL 连接地址 |
| `SECRET_KEY` | 是 | — | 至少 32 字节的随机密钥，用于 JWT 签发与后台会话签名 |
| `CORS_ORIGINS` | 否 | `["*"]` | 允许的跨域来源（JSON 数组），如 `["https://frontend.example"]` |
| `POOL_SIZE` | 否 | `10` | 连接池基础大小，按单进程独立计算 |
| `MAX_OVERFLOW` | 否 | `5` | 连接池最大溢出数，按单进程独立计算 |
| `JWT_EXPIRE_DAYS` | 否 | `30` | JWT 有效天数，须大于 0 |
| `LOG_LEVEL` | 否 | `INFO` | 应用日志级别，会覆盖 Uvicorn 的 `--log-level` |
| `OPENAPI_URL` | 否 | `/openapi.json` | OpenAPI 文档路径；设为空值（`OPENAPI_URL=`）可关闭文档页 |

### 3. 初始化数据库并启动服务

目标库已存在时可跳过 `migrations.ensure_db`（建库权限与 Schema 约束见[迁移说明](migrations/README.md)）：

```sh
uv sync --locked
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

启动后可在 [Swagger UI](http://127.0.0.1:8000/docs) 调试接口，或访问 `/health` 检查服务状态。

## SQLAdmin 后台（可选）

默认只安装基础 API 依赖。如需启用 SQLAdmin 管理后台（`/admin/`），附带 `admin` 依赖组启动即可：

```sh
uv run --locked --group admin uvicorn app.main:app --reload
```

不再需要后台时，执行 `uv sync --locked` 清理依赖，或直接删除 [app/admin.py](app/admin.py) 后重启。

## 接口调用示例

### 用户登录与图书读写

新库可先运行下面脚本交互式创建测试账号（后续示例默认使用 `alice` / `example-password`）：

```sh
uv run python -m tests.adduser
```

另开终端用 `curl` 和 `jq` 测试。`/books` 与 `/book` 共用 `book` 表，`/books` 写接口需携带 Bearer 令牌：

```sh
base=http://127.0.0.1:8000
credentials='{"username":"alice","password":"example-password"}'
token=$(curl -fsS --json "$credentials" "$base/token" | jq -er '.data.access_token')
book='{"book_no":"B001","title":"小王子","pages":96}'
id=$(curl -fsS -H "Authorization: Bearer $token" --json "$book" "$base/books" | jq -er '.id')
curl -fsS -X PATCH -H "Authorization: Bearer $token" --json '{"pages":128}' "$base/books/$id"
curl -fsS "$base/book/$id" | jq '.data'
```

### 表单与流式响应

下面依次演示原始表单、纯文本请求体，以及 JSON Lines、SSE（支持 `Last-Event-ID` 续传）和 CSV 三种流式响应，实现见 [app/api/demos/streaming.py](app/api/demos/streaming.py)：

```sh
curl -fsS -d 'template_ids=101&template_ids=102' "$base/example/raw-form"
curl -fsS -H 'Content-Type: text/plain' --data-binary 'hello' "$base/example/raw-body"
curl -N "$base/stream/json-lines"
curl -N -H 'Last-Event-ID: 8' "$base/stream/sse"
curl -fsS "$base/stream/csv" | head -n 3
```

## 示例索引

| 主题 | 入口与要点 | 相关源码 |
|---|---|---|
| REST 与偏移分页 | `GET /books?page=1&size=10`，默认不查总数（`total` 为 `null`） | [路由](app/api/book_rest.py) · [分页查询](app/core/pagination.py) |
| 游标分页与序列化 | `GET /book/q?pages=1&size=10`，通过 `next_cursor` 向后翻页 | [分页依赖](app/deps.py) · [分页模型](app/schemas/pagination.py) · [序列化](app/schemas/book_detail.py) |
| JWT 与依赖注入 | 对比 `PATCH /books/{book_id}`（路由校验）与 `POST /book/update`（注入当前用户） | [登录服务](app/services/auth.py) · [依赖定义](app/deps.py) |
| 异步事务边界 | 服务层只 `flush`，写路由负责 `commit`，异常自动回滚 | [会话管理](app/core/db.py) · [持久化测试](tests/integration/test_committed_writes.py) |
| 参数校验与上传 | `POST /example/upload` 将 `files` 与 `template_ids` 按顺序配对 | [参数示例](app/api/demos/param_examples.py) |
| 文件下载与后台任务 | `GET /files/download` 下载内存生成附件；`POST /bg/send-email` 模拟后台发信 | [文件示例](app/api/demos/files.py) · [后台任务](app/api/demos/background.py) |
| 请求日志与异常处理 | `GET /example/business-error` 触发 `400`，`GET /book/q?pages=-1` 触发 `422` | [日志工具](app/core/logging.py) · [异常处理](app/core/exception_handlers.py) |
| SQLAdmin（可选） | 使用测试账号登录 `/admin/` | [后台配置](app/admin.py) |

## 核心约定

- **响应与异常**：`/books` 采用标准 REST 与偏移分页，`/book` 采用统一包装格式；错误响应统一按 [app/schemas/response.py](app/schemas/response.py) 的 `code` / `msg` / `data` 返回。
- **时区**：PostgreSQL 会话、ORM 时间字段与日志时间统一为 `Asia/Shanghai`，不受宿主机时区影响。
- **日志**：本地与 Kubernetes 环境的访问日志均默认跳过 `/health`，其余请求记录方法、路径和状态码。若需记录脱敏后的查询参数和 JSON 请求体，在路由上挂载 `dependencies=[Depends(log_request)]` 即可。调试时可设 `LOG_LEVEL=DEBUG`，详见[日志配置](app/core/logging.py)。

## 按需裁剪

将本项目作为业务模板使用时，可按需删减：

- **移除演示接口**：在 [app/api/\_\_init\_\_.py](app/api/__init__.py) 中取消 `demo_router` 注册，删除 `app/api/demos/` 和 `tests/unit/demos/`。
- **只保留一种图书接口风格**：删去不需要的路由注册并同步调整测试即可；两组接口共用模型和服务层，互不影响。

## 测试

- **单元测试**：不依赖 `.env` 和数据库，可直接运行。
- **集成测试**：需显式设置 `TEST_DB_URL`，指向独立、可随时清空的 PostgreSQL 测试库（库名不能与 `DB_URL` 相同）。

```sh
# 单元测试
uv run --locked --group test pytest tests/unit

# 全部测试（含集成测试）
export TEST_DB_URL='postgresql+psycopg://postgres:postgres@localhost:5432/project_test'
uv run --locked --group test pytest

# 含 SQLAdmin 后台测试
uv run --locked --group test --group admin pytest
```

## 容器与部署

### Docker 镜像

镜像默认打包基础依赖与 `otel` 依赖组，以非特权用户运行。如需 SQLAdmin 后台，在 [Dockerfile](Dockerfile) 的 `uv sync` 命令末尾加上 `--group admin` 即可。

### Docker Compose

Compose 使用外部 PostgreSQL，启动时自动执行迁移再拉起 API。除 `DB_URL` 外还需提供 `SECRET_KEY`；连接宿主机数据库时，记得替换为容器内可访问的地址：

```sh
DB_URL='postgresql+psycopg://postgres:postgres@host.docker.internal:5432/project' docker compose up --build
```

### Kubernetes

准备好 `honey` 命名空间和支持动态供给的默认 StorageClass，在该命名空间的 `backend-secret` 中配置 `DB_URL` 和 `SECRET_KEY`。如使用本地密钥清单，先执行 `kubectl apply -f k8s/secret.yaml`。将 [迁移 Job](k8s/migration.yaml) 和 [后端 Deployment](k8s/deployment.yaml) 的镜像替换为同一固定版本。

每次部署先运行迁移 Job，成功后再更新后端。Job 只读取 `DB_URL`，需要能连接 PostgreSQL 的 `postgres` 维护库，缺少目标库或 schema 时还需相应的[创建权限](migrations/README.md)。

从旧版本升级时，请确认底层 StorageClass 支持将 `otel-data` PVC 从 1 GiB 扩容至 2 GiB；若不支持在线扩容，请先迁移数据到新卷再切换，避免直接删卷导致历史记录丢失。

```sh
kubectl create -f k8s/migration.yaml &&
kubectl -n honey wait --for=condition=complete job/backend-migration --timeout=300s &&
kubectl delete -f k8s/migration.yaml &&
kubectl apply -f k8s/otel-collector.yaml -f k8s/service.yaml -f k8s/deployment.yaml &&
kubectl -n honey rollout status deployment/otel-collector --timeout=360s &&
kubectl -n honey rollout status deployment/backend --timeout=120s
```

迁移失败或等待超时时，执行 `kubectl -n honey describe job/backend-migration` 和 `kubectl -n honey logs job/backend-migration` 排查。确认 Job 已结束并解决问题后，执行 `kubectl delete -f k8s/migration.yaml` 再重新部署。

OpenTelemetry 仅在 Kubernetes 环境启用，数据由 [k8s/otel-collector.yaml](k8s/otel-collector.yaml) 写入 `otel-data` PVC 的 `/data` 目录（修改配置后需执行 `kubectl -n honey rollout restart deployment/otel-collector` 生效）：

- `otel-traces.log`：入站请求链路、数据库连接与 SQL 耗时（上游标记不采样时，仅计入指标、不写链路）。
- `otel-metrics.log`：请求次数与耗时分布指标。
- `otel-logs.log`：ERROR 及以上级别的日志与异常堆栈，请求内错误可通过 Trace ID 关联对应链路。

三类日志独立轮转：单文件满 40 MiB 切分，最多保留 15 份备份，轮转时自动清理超量或超 14 天的备份。连同当前活跃文件总上限为 1,920 MiB（为 2 GiB 卷预留 128 MiB 余量）；低流量长时间未触发轮转时，当前文件中仍可能保留 14 天前的记录。

#### OpenTelemetry 环境变量（通常无需修改）

以下变量已在 [k8s/deployment.yaml](k8s/deployment.yaml) 中预置，无需写入本地 `.env` 或 `backend-secret`：

| 分组 | 环境变量 | 当前值 | 说明 |
|---|---|---|---|
| 服务与地址 | `OTEL_SERVICE_NAME` | `fastapi-sqlalchemy-demo` | 上报的服务名，需自定义时修改 |
| 服务与地址 | `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector:4318` | 采集器地址，服务名或端口变更时调整 |
| 采集与导出 | `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | OTLP 传输协议，与采集器 HTTP 入口一致 |
| 采集与导出 | `OTEL_SEMCONV_STABILITY_OPT_IN` | `database` | 启用新版数据库语义约定，匹配采集器脱敏规则 |
| 采集与导出 | `OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE` | `delta` | 按采样周期上报增量指标（请求次数与耗时分布） |
| 采集与导出 | `OTEL_PYTHON_LOG_HANDLER_LEVEL` | `error` | 仅向采集器转发 ERROR 及以上级别的 Python 日志 |
