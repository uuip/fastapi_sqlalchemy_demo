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

- **单元测试**：不依赖 `.env` 和数据库。部署测试使用 Helm 3.19 在本地渲染 Chart，无需集群。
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

### Kubernetes 开发（DevSpace）

[devspace.yaml](devspace.yaml) 复用 [Helm Chart](deploy/chart/)，迁移 Job 与单副本后端使用同一镜像。修改代码后手动重新部署，不启用文件同步和热重载。

开发机需安装 DevSpace 6、Docker CLI、Helm 3 和 kubectl。目标命名空间需有指向开发库的 `backend-secret`（`DB_URL`、`SECRET_KEY`），集群需有默认 StorageClass 和可用的 NodePort 30080。将下列示例替换为实际上下文、命名空间和可推送的仓库路径，确保节点有拉取权限。

```sh
export DEV_NAMESPACE=honey
export DEV_REGISTRY=harbor.example.local/dev
docker login harbor.example.local
```

两种方式默认使用 kubectl 当前上下文。指定 `--kube-context=dev-27` 只对本次命令生效，不修改当前上下文。可用 `kubectl config get-contexts` 查看可用名称。

`DEV_DOCKER_HUB` 默认为 `docker.io`，可用 `export DEV_DOCKER_HUB=docker.m.daocloud.io` 更换镜像源。两种方式都用它拉取 Collector 和 BusyBox。仅 `amd64` 模式还用它拉取 BuildKit 和 Dockerfile 解析器。

#### 目标为 x64（Linux AMD64）

本机需安装 Docker Buildx，ARM64 开发机也可使用。DevSpace 在构建前将选定的上下文写入临时配置，Buildx 和 Helm 使用同一集群。构建、迁移和后端都在该集群的 AMD64 节点上运行。以下命令任选一条。

```sh
# 使用指定集群
devspace deploy -p amd64 --kube-context=dev-27 -n "$DEV_NAMESPACE"

# 使用当前集群
devspace deploy -p amd64 -n "$DEV_NAMESPACE"
```

集群须允许创建非 root BuildKit 并访问 [Dockerfile](Dockerfile) 中的镜像源和 PyPI。`amd64` 构建推送镜像时默认允许 HTTP，请使用可信开发仓库。

#### 本地 Docker 构建（默认）

本机 Docker 服务端与目标节点同架构时可省略 `-p amd64`。使用自定义 Docker 上下文且 DevSpace 找不到套接字时，先执行 `export DOCKER_HOST=$(docker context inspect --format '{{.Endpoints.docker.Host}}')`。

```sh
devspace deploy -n "$DEV_NAMESPACE"
```

两种方式均可将 `deploy` 换成 `dev`，部署后转发 [localhost:8000](http://localhost:8000/health) 并显示后端日志。按 Ctrl+C 结束转发，保留集群中的服务。

### Kubernetes 离线部署

开发侧维护 [Helm Chart](deploy/chart/)，现场只保留一份覆盖配置。联网构建机需要 Bash、Docker 28+、Helm 3.19、yq v4（Mike Farah）、sha256sum 和 tar。使用与目标节点架构一致的 Docker 主机打包。

```sh
./deploy/package.sh 0.1.0
```

省略版本时使用 [Chart.yaml](deploy/chart/Chart.yaml) 的 `version`。发布时为每次构建指定新的版本号，同时用于 Chart 和后端镜像。脚本从渲染结果提取应用、迁移和初始化容器镜像，生成 `dist/fastapi-demo-<版本>-linux-<架构>.tar.gz`。

离线现场按[安装说明](deploy/README.md)准备内网仓库、`honey` 命名空间、存储和 `backend-secret`。首次安装参考 [values.example.yaml](deploy/values.example.yaml) 填写仓库地址和现场覆盖项。安装与升级都在新包的解压目录中执行。

```sh
./install.sh -f /etc/fastapi-demo/values.yaml
```

Helm 在安装和升级前执行[迁移 Job](deploy/chart/templates/migration.yaml)。Job 只读取 `DB_URL`，成功后自动删除，失败时保留日志并阻止后端更新。数据库权限与 schema 限制见[迁移说明](migrations/README.md)。

OpenTelemetry 仅在 Kubernetes 环境启用，[Collector](deploy/chart/templates/otel-collector.yaml) 将数据写入 `otel-data` PVC 的 `/data` 目录。Chart 内的采集配置变更会触发 Collector 重建。

- `otel-traces.log`：入站请求链路、数据库连接与 SQL 耗时（上游标记不采样时，仅计入指标、不写链路）。
- `otel-metrics.log`：请求次数与耗时分布指标。
- `otel-logs.log`：ERROR 及以上级别的日志与异常堆栈，请求内错误可通过 Trace ID 关联对应链路。

三类日志独立轮转：单文件满 40 MiB 切分，最多保留 15 份备份，轮转时自动清理超量或超 14 天的备份。连同当前活跃文件总上限为 1,920 MiB（为 2 GiB 卷预留 128 MiB 余量）；低流量长时间未触发轮转时，当前文件中仍可能保留 14 天前的记录。

#### OpenTelemetry 环境变量（通常无需修改）

以下变量已在 [Deployment](deploy/chart/templates/deployment.yaml) 中预置，无需写入本地 `.env` 或 `backend-secret`：

| 分组 | 环境变量 | 当前值 | 说明 |
|---|---|---|---|
| 服务与地址 | `OTEL_SERVICE_NAME` | `fastapi-sqlalchemy-demo` | 上报的服务名，需自定义时修改 |
| 服务与地址 | `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector:4318` | 采集器地址，服务名或端口变更时调整 |
| 采集与导出 | `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | OTLP 传输协议，与采集器 HTTP 入口一致 |
| 采集与导出 | `OTEL_SEMCONV_STABILITY_OPT_IN` | `database` | 启用新版数据库语义约定，匹配采集器脱敏规则 |
| 采集与导出 | `OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE` | `delta` | 按采样周期上报增量指标（请求次数与耗时分布） |
| 采集与导出 | `OTEL_PYTHON_LOG_HANDLER_LEVEL` | `error` | 仅向采集器转发 ERROR 及以上级别的 Python 日志 |
