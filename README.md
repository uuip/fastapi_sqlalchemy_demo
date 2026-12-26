# FastAPI + SQLAlchemy 示例

这是一个基于 FastAPI、异步 SQLAlchemy 和 PostgreSQL 的示例项目。项目围绕同一张 `book` 表，对照演示了两种常见的接口设计风格：

- `/books`：标准 REST 风格、偏移分页、路由级登录校验
- `/book`：统一响应包装、游标分页、通过依赖注入获取当前用户

用户通过 `POST /token` 登录，账号信息存放在独立的 `user` 表中。认证部分仅演示身份校验，未包含角色权限或资源归属控制。

## 快速开始

### 1. 环境准备

本地需预先安装 Python、uv 和 PostgreSQL。项目要求 Python 3.14 及以上的 3.x 版本，本地开发默认使用 Python 3.15，容器镜像使用 Python 3.14。以下所有命令均在项目根目录执行。

### 2. 配置环境变量

首次使用时复制 `.env.example` 生成 `.env`，并自动追加一个随机的 `SECRET_KEY`；如果已有 `.env`，请保留原文件并检查其中的 `DB_URL` 与 `SECRET_KEY`：

```sh
if [ ! -e .env ]; then
  cp .env.example .env
  printf 'SECRET_KEY=%s\n' "$(openssl rand -hex 32)" >> .env
fi
```

环境变量说明如下：

| 变量名 | 是否必填 | 默认值 | 说明 |
|---|---|---|---|
| `DB_URL` | 是 | — | PostgreSQL 连接地址，需将 `.env` 中的示例地址替换为实际地址 |
| `SECRET_KEY` | 是 | — | 去除首尾空白后至少 32 字节，建议使用随机密钥。API 用它签发 JWT，后台使用由此派生的密钥签名 Cookie（升级后原后台会话需重新登录；保留原密钥时已签发的 JWT 依然有效） |
| `CORS_ORIGINS` | 否 | `["*"]` | 允许的跨域来源，JSON 数组格式，例如 `["https://frontend.example"]` |
| `POOL_SIZE` | 否 | `10` | 数据库连接池基础大小，按每个工作进程独立计算 |
| `MAX_OVERFLOW` | 否 | `5` | 数据库连接池最大溢出连接数，按每个工作进程独立计算 |
| `JWT_EXPIRE_DAYS` | 否 | `30` | 令牌有效天数，必须大于 0 |
| `LOG_LEVEL` | 否 | `INFO` | 应用日志级别 |
| `OPENAPI_URL` | 否 | `/openapi.json` | OpenAPI 文档地址；设为 `OPENAPI_URL=`（留空）可关闭 OpenAPI 及文档页面 |

### 3. 初始化数据库并启动服务

如果目标数据库已经存在，可跳过建库命令 `migrations.ensure_db`（建库权限及 Schema 约束见[迁移说明](migrations/README.md)）：

```sh
uv sync --locked
uv run python -m migrations.ensure_db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

服务启动后可访问：

- [Swagger UI](http://127.0.0.1:8000/docs)：在线接口文档与调试页面
- `/health`：健康检查接口，用于确认服务可正常响应（实现见 [app/factory.py](app/factory.py)）

## 可选的 SQLAdmin 后台

默认环境只安装基础 API 所需依赖。如需同时启用 SQLAdmin 管理后台，可通过 `admin` 依赖组启动：

```sh
uv run --locked --group admin uvicorn app.main:app --reload
```

当已安装后台依赖且保留 [app/admin.py](app/admin.py) 时，应用会自动挂载[管理后台](http://127.0.0.1:8000/admin/)。

如需移除后台，可任选其一：

- 停服后运行 `uv sync --locked` 清理后台依赖，再按默认命令重启；
- 直接移除 `app/admin.py` 并重启，此时 `/admin/` 会返回 404，基础 API 不受影响。

## 接口调用示例

### 图书读写与用户登录

对于新初始化的数据库，可先运行以下命令交互式创建测试用户（已有账号可直接跳过）：

```sh
uv run python -m tests.adduser
```

下面的示例假设已创建用户名 `alice`、密码 `example-password`，请另开终端并确认本地已安装 `curl` 与 `jq`。`/books` 与 `/book` 两组接口操作的是同一批图书数据，重复的图书编号会返回 `409`：

```sh
base=http://127.0.0.1:8000
credentials='{"username":"alice","password":"example-password"}'
token=$(curl -fsS --json "$credentials" "$base/token" | jq -er '.data.access_token')
book='{"book_no":"B001","title":"小王子","pages":96}'
id=$(curl -fsS -H "Authorization: Bearer $token" --json "$book" "$base/books" | jq -er '.id')
curl -fsS -X PATCH -H "Authorization: Bearer $token" --json '{"pages":128}' "$base/books/$id"
curl -fsS "$base/book/$id" | jq '.data'
```

行为说明：

- `/books` 的写操作（`POST` / `PUT` / `PATCH` / `DELETE`）均需 Bearer 令牌认证；`POST /books` 返回 `201` 并在 `Location` 响应头中给出新建资源的 URI。
- `GET /books` 支持偏移分页与过滤排序（`q`、`book_no`、`min_pages`、`max_pages`、`sort`），直接返回标准分页结构（无 `code` 包装字段）。
- 最后一条请求会返回编号为 `B001`、书名为《小王子》、`pages` 为 `128` 且带东八区时间戳的图书详情。
- `PATCH /books/{book_id}` 只更新请求中提交的字段，若显式传入 `null` 会返回 `422`。
- `POST /book/update` 会在响应中返回 `operator`，值为当前登录用户的用户名。

### 表单与流式响应

沿用上面的 `base=http://127.0.0.1:8000`，可直接体验原始表单、纯文本请求体和三种流式输出：

```sh
curl -fsS -d 'template_ids=101&template_ids=102' "$base/example/raw-form"
curl -fsS -H 'Content-Type: text/plain' --data-binary 'hello' "$base/example/raw-body"
curl -N "$base/stream/json-lines"
curl -N -H 'Last-Event-ID: 8' "$base/stream/sse"
curl -fsS "$base/stream/csv" | head -n 3
```

行为说明：

- 原始表单接口会完整保留同名字段的所有值；原始请求体接口按 UTF-8 解码文本。
- [流式示例](app/api/demos/streaming.py) 依次演示了逐行 JSON（JSON Lines）、从第 9 步断点续传的 SSE，以及带表头的 CSV 导出。
- SSE 的 `Last-Event-ID` 仅接受 `0`–`10` 或 `final`：传入 `final` 返回 `204`，越界或非法值返回 `422`。

## 示例索引

| 主题 | 验证方式与要点 | 相关源码 |
|---|---|---|
| REST 与偏移分页 | `GET /books?page=1&size=10` 默认只查当前页，`total` 为 `null`；如需返回总数，可取消 `offset_page()` 中的计数注释 | [路由](app/api/book_rest.py) · [分页查询](app/core/pagination.py) |
| 游标分页与序列化 | `GET /book/q?pages=1&size=10` 通过 `next_cursor` 向后翻页，两种分页的单页上限均为 200 | [分页依赖](app/deps.py) · [分页模型](app/schemas/pagination.py) · [序列化](app/schemas/book_detail.py) |
| JWT 与依赖注入 | `PATCH /books/{book_id}` 通过 `dependencies=[UserDep]` 校验身份，`POST /book/update` 通过 `user: UserDep` 获取当前用户 | [登录服务](app/services/auth.py) · [依赖定义](app/deps.py) |
| 异步事务边界 | 服务层只执行 `flush`，写路由负责 `commit`，会话依赖在异常时自动回滚 | [会话管理](app/core/db.py) · [持久化测试](tests/integration/test_committed_writes.py) |
| 参数校验与上传 | `POST /example/upload` 将上传的 `files` 与 `template_ids` 按顺序一一配对 | [参数示例](app/api/demos/param_examples.py) |
| 文件下载与后台任务 | `GET /files/download` 下载内存生成的中文文件名附件；`POST /bg/send-email` 模拟异步发信 | [文件示例](app/api/demos/files.py) · [后台任务](app/api/demos/background.py) |
| 请求日志与异常处理 | `GET /example/business-error` 触发 `400` 业务异常，`GET /book/q?pages=-1` 触发 `422` 参数校验错误 | [日志工具](app/core/logging.py) · [异常处理](app/core/exception_handlers.py) |
| SQLAdmin（可选） | 使用创建的测试用户登录 `/admin/`；编辑用户时密码留空可保持原密码不变 | [后台配置](app/admin.py) |

## 架构与核心约定

### 应用入口与响应格式

- **应用对象**：[app/factory.py](app/factory.py) 的 `create_app()` 返回标准的 `FastAPI` 实例，`wrap_cors()` 在最外层包裹 CORS 中间件；[app/main.py](app/main.py) 导出底层实例 `api` 与最终 ASGI 应用 `app`。
- **分页响应**：服务层仅返回纯粹的分页数据，不掺杂 HTTP 包装字段；接口层中 `GET /books` 直接返回纯偏移分页结构（`page`、`size`、`total`、`data`，默认跳过计数、`total` 为 `null`），`GET /book/q` 则使用 `Rsp[CursorPage[BookDetail]]` 将游标分页对象包装在 `data` 中。
- **异常处理**：错误响应遵循 [app/schemas/response.py](app/schemas/response.py) 中定义的 `code` / `msg` / `data` 约定。遇到未捕获异常时，应用生成统一格式的 `500` 响应并交由 `ServerErrorMiddleware` 继续向 ASGI 服务器抛出，由服务器记录一次完整堆栈。

### 时区与时间处理

图书接口与 PostgreSQL 会话统一使用 `Asia/Shanghai`（东八区），不依赖宿主机时区设置：

- **读取与展示**：ORM 会将查出的时间统一转换为 `Asia/Shanghai`，[图书响应模型](app/schemas/book_detail.py) 直接按 ISO 8601 格式序列化。例如数据库中的 `2025-12-31T16:30:00Z`，在详情与分页接口中均输出为 `2026-01-01T00:30:00+08:00`。
- **写入与存储**：[ORM 基类映射](app/models/base.py) 要求直接写入的 `datetime` 必须带有时区信息；图书的创建与更新时间由数据库自动生成，字段类型为 `TIMESTAMP(0) WITH TIME ZONE`。
- **连接与令牌**：[数据库连接配置](app/core/db.py) 会在建立连接时显式指定东八区，同时保留 `DB_URL` 中的其余参数；JWT 过期时间仍按绝对时间计算。

### 日志与请求记录

- **统一日志配置**：[日志模块](app/core/logging.py) 基于 Python 标准库实现，包含脱敏过滤、东八区格式化与请求日志依赖；应用入口调用 `setup_logging()` 与 `unify_uvicorn_logging()`，将 Uvicorn 的服务日志与访问日志并入同一格式。
- **时间与级别**：日志时间戳按 `Asia/Shanghai` 输出，精度为毫秒。默认级别为 `INFO`，调试时可临时指定级别启动：
  ```sh
  LOG_LEVEL=DEBUG uv run uvicorn app.main:app
  ```
- **按需记录请求**：在需要记录入参的路由上添加 `dependencies=[Depends(log_request)]`（参考 [JSON 请求示例](app/api/demos/param_examples.py)）。该依赖会在端点参数校验完成前执行：
  - 记录脱敏后的查询参数。对于 `POST` / `PUT` / `PATCH`，仅当 `Content-Type` 为 `application/json` 或 `application/*+json` 时展开脱敏后的 JSON 正文，超过 64 KiB 时仅记录字节数。
  - 缺少 `Content-Type`、提交表单或上传文件时，不展开正文。
  - 当日志级别高于 `INFO` 时自动跳过请求日志处理。

## 裁剪示例

如果要将本项目作为业务模板复用，建议直接从 Git 导出，避免带入本地 `.env`、IDE 请求历史和各类缓存文件：

- **仅保留业务接口**：在 [app/api/\_\_init\_\_.py](app/api/__init__.py) 中删除 `demo_router` 的导入和注册，随后移除 `app/api/demos/` 与 `tests/unit/demos/` 目录。
- **仅保留一种图书接口风格**：移除不需要的那一组路由的导入与注册，并同步调整对应的业务测试。两组接口共用同一张 `book` 表与增删改查服务，互不耦合。

## 测试

测试分为单元测试和集成测试两部分：

- **单元测试**：不依赖 `.env` 文件和数据库，可直接运行。
- **集成测试**：只需显式导出 `TEST_DB_URL`，指向一个**独立、已创建、可随时清空的 PostgreSQL 测试库**。
  - 运行期间会清空测试库中的模型表和迁移版本表。若环境变量或 `.env` 中配置了 `DB_URL`，测试库名称必须与之不同，以防误删数据。
  - 普通请求测试与后台视图测试各自打开独立会话，每个用例结束后回滚外层事务；独立提交测试则会通过另一条连接校验持久化结果并自行清理数据。

```sh
# 仅运行单元测试
uv run --locked --group test pytest tests/unit

# 运行全部测试（含集成测试）
export TEST_DB_URL='postgresql+psycopg://postgres:postgres@localhost:5432/project_test'
uv run --locked --group test pytest
```

未安装 `admin` 依赖组时，测试套件会自动跳过 SQLAdmin 专属用例。保留后台源码并追加 `--group admin` 即可执行包含后台在内的全部测试：

```sh
uv run --locked --group test --group admin pytest
```

## 容器与部署

### Docker 镜像

镜像默认仅安装基础运行依赖，并以非特权用户 UID/GID `10001:10001` 运行。如需构建包含 SQLAdmin 后台的镜像，在 [Dockerfile](Dockerfile) 的 `uv sync` 命令末尾添加 `--group admin` 即可。

### Docker Compose

Compose 使用外部 PostgreSQL。迁移服务只接收 `DB_URL`，迁移成功后启动 API。API 还需要 `SECRET_KEY`，可选配置见上表。终端环境变量优先于 `.env`。连接宿主机上的 PostgreSQL 时，请使用容器内可访问的地址。

```sh
DB_URL='postgresql+psycopg://postgres:postgres@host.docker.internal:5432/project' docker compose up --build
```

### Kubernetes

Kubernetes 部署清单位于 `k8s/` 目录，包含 [Deployment](k8s/deployment.yaml) 与 [Service](k8s/service.yaml) 两份配置。
