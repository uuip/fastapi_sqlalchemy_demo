# FastAPI + SQLAlchemy 示例

基于 FastAPI、异步 SQLAlchemy 和 PostgreSQL 的示例项目。

项目围绕同一张 `book` 表，演示两种常见接口风格：

- `/books`：标准 REST、偏移分页、路由级登录校验
- `/book`：统一响应包装、游标分页、依赖注入获取当前用户

登录统一走 `POST /token`。认证仅作基础示例，不含角色权限与资源归属控制。

**导航**：[快速开始](#快速开始) · [接口调用示例](#接口调用示例) · [示例索引](#示例索引) · [核心约定](#核心约定) · [测试](#测试) · [容器与部署](#容器与部署)

---

## 快速开始

### 1. 环境准备

预先安装 Python 3.14+、`uv` 和 PostgreSQL。以下命令均在项目根目录执行。

### 2. 配置环境变量

复制 `.env.example` 生成 `.env`，写入随机 `SECRET_KEY`，并把 `DB_URL` 改为你的 PostgreSQL 地址：

```sh
if [ ! -e .env ]; then
  cp .env.example .env
  printf 'SECRET_KEY=%s\n' "$(openssl rand -hex 32)" >> .env
fi
```

| 变量名 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `DB_URL` | 是 | — | PostgreSQL 连接地址 |
| `SECRET_KEY` | 是 | — | 至少 32 字节随机密钥，用于 JWT 与后台会话签名 |
| `CORS_ORIGINS` | 否 | `["*"]` | 允许的跨域来源（JSON 数组），如 `["https://frontend.example"]` |
| `POOL_SIZE` | 否 | `10` | 连接池基础大小（按单进程计算） |
| `MAX_OVERFLOW` | 否 | `5` | 连接池最大溢出数（按单进程计算） |
| `JWT_EXPIRE_DAYS` | 否 | `30` | JWT 有效天数，须大于 0 |
| `LOG_LEVEL` | 否 | `INFO` | 应用日志级别，覆盖 Uvicorn 的 `--log-level` |
| `OPENAPI_URL` | 否 | `/openapi.json` | OpenAPI 文档路径；设为空（`OPENAPI_URL=`）可关闭文档页 |

### 3. 初始化数据库并启动

目标库已存在时可跳过 `migrations.ensure_db`（权限与 schema 要求见[迁移说明](migrations/README.md)）：

```sh
uv sync --locked
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

启动后可访问 [Swagger UI](http://127.0.0.1:8000/docs) 调试，或请求 `/health` 检查状态。

## SQLAdmin 后台（可选）

默认只装基础 API 依赖。需要 `/admin/` 管理后台时，加上 `admin` 依赖组即可：

```sh
uv run --locked --group admin uvicorn app.main:app --reload
```

不再需要时，执行 `uv sync --locked` 清理依赖，或删除 [app/admin.py](app/admin.py) 后重启。

## 接口调用示例

### 用户登录与图书读写

先运行脚本交互式建测试账号（示例默认 `alice` / `example-password`）：

```sh
uv run python -m tests.adduser
```

再开终端用 `curl` 和 `jq` 验证（`/books` 写接口需携带 Bearer 令牌）：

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

演示原始表单、纯文本请求体，以及 JSON Lines、SSE（支持 `Last-Event-ID` 续传）与 CSV 流式响应（见 [streaming.py](app/api/demos/streaming.py)）：

```sh
curl -fsS -d 'template_ids=101&template_ids=102' "$base/example/raw-form"
curl -fsS -H 'Content-Type: text/plain' --data-binary 'hello' "$base/example/raw-body"
curl -N "$base/stream/json-lines"
curl -N -H 'Last-Event-ID: 8' "$base/stream/sse"
curl -fsS "$base/stream/csv" | head -n 3
```

## 示例索引

| 主题 | 入口与要点 | 源码 |
|---|---|---|
| REST 与偏移分页 | `GET /books?page=1&size=10`，默认不查总数（`total` 为 `null`） | [路由](app/api/book_rest.py) · [分页](app/core/pagination.py) |
| 游标分页与序列化 | `GET /book/q?pages=1&size=10`，用 `next_cursor` 向后翻页 | [依赖](app/deps.py) · [模型](app/schemas/pagination.py) · [序列化](app/schemas/book_detail.py) |
| JWT 与依赖注入 | 对比 `PATCH /books/{book_id}`（路由校验）与 `POST /book/update`（注入用户） | [认证](app/services/auth.py) · [依赖](app/deps.py) |
| 异步事务边界 | 服务层只 `flush`，写路由负责 `commit`，异常自动回滚 | [会话](app/core/db.py) · [集成测试](tests/integration/test_committed_writes.py) |
| 参数校验与上传 | `POST /example/upload` 按顺序配对 `files` 与 `template_ids` | [示例](app/api/demos/param_examples.py) |
| 文件下载与后台任务 | `GET /files/download` 内存附件；`POST /bg/send-email` 后台发信 | [文件](app/api/demos/files.py) · [后台任务](app/api/demos/background.py) |
| 日志与异常处理 | `GET /example/business-error` 触发 `400`；`GET /book/q?pages=-1` 触发 `422` | [日志](app/core/logging.py) · [异常处理](app/core/exception_handlers.py) |
| SQLAdmin（可选） | 用测试账号登录 `/admin/` | [后台](app/admin.py) |

## 核心约定

- **响应与异常**：`/books` 走标准 REST，`/book` 走统一包装；错误响应统一按 [response.py](app/schemas/response.py) 的 `code` / `msg` / `data` 格式返回。
- **统一时区**：PostgreSQL 会话、ORM 时间字段和日志时间固定为 `Asia/Shanghai`，不受宿主机影响。
- **请求日志**：
  - 访问日志默认跳过 `/health`，其余记录方法、路径与状态码。
  - 需要记录脱敏后的查询参数和 JSON 请求体时，给路由加上 `dependencies=[Depends(log_request)]`。
  - 排查问题可设 `LOG_LEVEL=DEBUG`，详见 [logging.py](app/core/logging.py)。

## 按需裁剪

拿来做业务模板时，可直接删掉不需要的部分：

- **移除演示接口**：在 [app/api/\_\_init\_\_.py](app/api/__init__.py) 取消 `demo_router` 注册，删除 `app/api/demos/` 与 `tests/unit/demos/`。
- **只留一套图书接口**：删掉另一套路由注册并调整对应测试即可，两套接口共用模型和服务层。

## 测试

- **单元测试**：不依赖 `.env`、数据库和 K8s 集群。部署测试会调用 `deploy/tools/`（可先跑 `./deploy/tools/download.py`）或 `PATH` 中的 Helm、Helmfile、regctl 与 yq v4。
- **集成测试**：需设置 `TEST_DB_URL` 指向独立的 PostgreSQL 测试库（库名不可与 `DB_URL` 相同）。

```sh
# 单元测试
uv run --locked --group test pytest tests/unit

# 全部测试（含集成测试）
export TEST_DB_URL='postgresql+psycopg://postgres:postgres@localhost:5432/project_test'
uv run --locked --group test pytest

# 含 SQLAdmin 测试
uv run --locked --group test --group admin pytest
```

## 容器与部署

### Docker 镜像与 Compose

- **镜像**：[Dockerfile](Dockerfile) 默认安装基础依赖与 `otel` 组，以非 root 用户运行。需要 SQLAdmin 时，在 `uv sync` 末尾追加 `--group admin`。
- **Compose**：连接外部 PostgreSQL，启动时先迁移再启 API。除 `DB_URL` 外还需 `SECRET_KEY`（连宿主机库请用容器可达地址）：

```sh
DB_URL='postgresql+psycopg://postgres:postgres@host.docker.internal:5432/project' docker compose up --build
```

### Kubernetes 开发（DevSpace）

[DevSpace](devspace.yaml) 直接渲染 [backend](deploy/charts/backend/) 与 [frontend](deploy/charts/frontend/) Chart 部署（仅注入构建镜像，沿用 Chart 自身默认值，后端与迁移 Job 共用镜像）。

- **集群前置**：目标命名空间已有可用 PostgreSQL，具备连接 Secret `demo-pg-app`（键 `uri`，用 `deps` 包部署 CNPG 时自动生成）与密钥 Secret `backend-secret`（键 `SECRET_KEY`）。如需调整副本数、Secret 等配置，直接修改对应 Chart 的 `values.yaml`。
- **本机工具**：DevSpace 6、Docker CLI、Helm 3/4、kubectl（`-p amd64` 模式另需 Docker Buildx）。

设置环境变量并登录仓库（也可直接改 [devspace.yaml](devspace.yaml) 默认值）：

```sh
export DEV_NAMESPACE=honey
export DEV_REGISTRY=harbor.example.local/dev
export AMD64_DOCKER_HOST=ssh://root@amd64-node.example.local # 仅 -p amd64 需要
docker login harbor.example.local
```

按目标节点架构选择构建方式（默认用当前 `kubectl` context，可加 `--kube-context=<name>` 覆盖）：

| 构建方式 | 适用场景 | 部署命令 |
|---|---|---|
| **本地构建（默认）** | 本机 Docker 与集群节点同架构 | `devspace deploy -n "$DEV_NAMESPACE"` |
| **远端构建（`-p amd64`）** | ARM64 开发机部署到 AMD64 集群 | `devspace deploy -p amd64 -n "$DEV_NAMESPACE"` |

使用要点：

- **交互调试**：把 `deploy` 换成 `dev`，自动转发[前端](http://localhost:8080/)与[后端](http://localhost:8000/health)端口并聚合日志；`Ctrl+C` 只停转发，不删服务。
- **自定义 Docker context**：若 DevSpace 找不到套接字，先执行 `export DOCKER_HOST=$(docker context inspect --format '{{.Endpoints.docker.Host}}')`。
- **远端构建前提**：`-p amd64` 需已配好 SSH 免密，且远端节点可拉取基础镜像、访问 PyPI 并信任开发仓库（HTTP 仓库需在远端 `/etc/docker/daemon.json` 配 `insecure-registries`）。

### Kubernetes 离线部署

离线交付拆成 **`deps`（依赖包）** 与 **`app`（应用包）**，各自内置 Linux 工具链与 `install.sh`：

- **联网打包**：首次手动运行 `./deploy/tools/download.py` 准备工具，再执行 `./deploy/package.py all 0.2.0`（或单独打 `deps` / `app`），详见[打包指南](deploy/README.package.md)。
- **离线安装**：先用包内 `./bin/regctl registry login` 登录 Harbor，再依次安装 `deps` 与 `app`。日常升级只需跑新版 `app` 包的 `./install.sh -f /etc/fastapi-demo/site.yaml`，详见[安装指南](deploy/README.install.md)。

### Kubernetes 迁移与遥测

- **自动迁移**：Helm 安装和升级前自动运行[迁移 Job](deploy/charts/backend/templates/migration.yaml)（只读 `DB_URL`）。成功自动删除，失败保留日志并阻断滚动，详见[迁移说明](migrations/README.md)。
- **遥测采集**：后端通过 `opentelemetry-instrument` 上报到 `otelEndpoint`（默认 `http://otel-collector:4318`）。DevSpace 不部署 Collector；`deps` 包自带的 [OTel Collector](deploy/charts/otel/templates/configmap.yaml) 会脱敏并落盘到 `4 GiB` 的 `otel-data` PVC（`/data`），修改配置自动重启。

| 落盘文件 | 内容 | 轮转策略 |
|---|---|---|
| `otel-traces.log` | 请求链路、数据库连接与 SQL 耗时 | 单文件 `40 MiB`，最多 15 份备份或 14 天 |
| `otel-metrics.log` | 请求次数与耗时分布 | 同上 |
| `otel-logs.log` | `ERROR` 及以上日志与堆栈（可按 Trace ID 关联） | 同上 |

> 3 类日志合计轮转上限约 `1.9 GiB`，适配 `4 GiB` 卷。低流量未触发轮转时，活跃文件内仍可能保留 14 天前记录。

<details>
<summary>预置 OpenTelemetry 环境变量（通常无需修改，无需写入本地 <code>.env</code>）</summary>

以下变量已在 [Deployment](deploy/charts/backend/templates/deployment.yaml) 中预置：

| 分组 | 环境变量 | 默认值 | 说明 |
|---|---|---|---|
| 服务与地址 | `OTEL_SERVICE_NAME` | `fastapi-sqlalchemy-demo` | 上报服务名 |
| 服务与地址 | `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector:4318` | 采集器 HTTP 地址 |
| 采集与导出 | `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | OTLP 传输协议 |
| 采集与导出 | `OTEL_SEMCONV_STABILITY_OPT_IN` | `database` | 启用新版数据库语义约定，匹配脱敏规则 |
| 采集与导出 | `OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE` | `delta` | 上报周期增量指标 |
| 采集与导出 | `OTEL_PYTHON_LOG_HANDLER_LEVEL` | `error` | 仅转发 `ERROR` 及以上 Python 日志 |

</details>
