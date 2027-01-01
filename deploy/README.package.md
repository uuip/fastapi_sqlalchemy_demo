# 离线交付打包指南

本指南面向联网构建机或 CI，介绍如何使用 [package.py](package.py) 制作 `deps` 与 `app` 离线包。

现场安装步骤见 [README.install.md](README.install.md)。

```text
./deploy/tools/download.py（手动按 SHA-256 下载并缓存工具链）
           │
           ▼
./deploy/package.py all 0.2.0
   ├── deps 包：拉取外部 Chart + 依赖镜像 ─▶ 渲染核对镜像 ─▶ dist/fastapi-demo-deps-*.tar.gz（+ .sha256）
   └── app  包：Bake 构建前后端 + 本地 Chart ─▶ 渲染核对镜像 ─▶ dist/fastapi-demo-app-*.tar.gz（+ .sha256）
```

---

## 一、双包划分

| 包类型 | 包含组件 | 打包时机 |
|---|---|---|
| **`deps`（依赖包）** | CloudNativePG Operator、PostgreSQL HA（3 实例）、OTel Collector | 首次交付，或中间件版本/配置变更时 |
| **`app`（应用包）** | FastAPI 后端（含迁移 Hook Job）、Nginx 静态前端 | 日常业务发版，不触碰依赖包 |

每个离线包完全自包含，内置以下内容：

- 目标 Linux 架构的工具链：`regctl`、`helm`、`helmfile`、`yq`、`helm-diff` 插件
- 打包好的 Chart `.tgz`
- 去重后的 `images/oci/` 镜像目录
- 只读清单 `release.yaml`、安装脚本 `install.sh` 与配置模板 `config/values.example.yaml`

组件来源说明：

- **PostgreSQL**：使用 [CloudNativePG 官方 Charts](https://cloudnative-pg.github.io/charts/)（`cloudnative-pg` + `cluster`），版本与 SHA-256 在 [catalog.yaml](catalog.yaml) 中锁定。
- **OTel Collector**：使用[本地 Chart](charts/otel/)，就绪探针检查 `13133` 端口的 `health_check` 扩展。

---

## 二、构建机要求

- **本机依赖**：只需 `uv`；打 `app` 包另需 `docker` 与 `docker buildx`；打 `deps` 包不依赖 Docker；`git` 可选。无需系统 `tar`。
- **Python 隔离**：[package.py](package.py) 和 [tools/download.py](tools/download.py) 使用 PEP 723 内联依赖（`Python >= 3.11`、`pyyaml`），由 `uv run --script` 自动拉起，与业务依赖解耦。

### 工具链平台对应关系

首次构建或升级工具版本前，先手动运行 `./deploy/tools/download.py` 按 SHA-256 验签并缓存工具（已缓存的自动跳过）。`package.py` 仅读取本地已缓存的工具，不会自动联网下载。

| 构建机平台 | 打包阶段工具（本机执行） | 离线包内置工具（现场执行） | 产出架构 |
|---|---|---|---|
| macOS ARM64 | `darwin-arm64`（`helm`、`helmfile`、`regctl`） | `linux-arm64`（全套工具 + `helm-diff`） | `linux-arm64` |
| Linux x86_64 | `linux-amd64`（共用） | `linux-amd64`（全套工具 + `helm-diff`） | `linux-amd64` |
| Linux ARM64 | `linux-arm64`（共用） | `linux-arm64`（全套工具 + `helm-diff`） | `linux-arm64` |

---

## 三、打包命令

在仓库根目录执行（也可用 `uv run --script deploy/package.py ...`）：

```sh
# 0. 首次准备工具链（或升级 catalog.yaml 工具版本后手动执行）
./deploy/tools/download.py

# 1. 日常发版：只打应用包（自动复用 BuildKit 层缓存）
./deploy/package.py app 0.2.0

# 2. 首次交付或中间件升级：单独打依赖包（不依赖 Docker）
./deploy/package.py deps

# 3. 一次打齐双包（命令行版本号只作用于 app，deps 沿用 catalog.yaml）
./deploy/package.py all 0.2.0
```

### 打包约定

- **版本规则**：
  - `deps` 版本固定取自 [catalog.yaml](catalog.yaml)（传入命令行版本会报错），同步写入 `otel` Chart 的 `version`。
  - `app` 版本须为 SemVer（如 `0.2.0`，由 `helm package` 校验），同步写入 `release.yaml` 与前后端 Chart 的 `version` / `appVersion`。
- **镜像构建**：通过 `docker buildx bake -f docker-bake.hcl --provenance=false` 构建，取摘要前 12 位作 Tag。只改后端时，前端直接复用缓存。
- **出包核对**：归档前自动跑一遍 `helmfile template --skip-tests`，确认渲染出的全部镜像与 `release.yaml` 完全一致，有偏差即中止。
- **原子产出**：先在临时目录打包并生成 `.sha256` 校验文件，最后原子替换 `dist/` 下产物：
  - `dist/fastapi-demo-deps-<版本>-linux-<架构>.tar.gz`（及 `.tar.gz.sha256`）
  - `dist/fastapi-demo-app-<版本>-linux-<架构>.tar.gz`（及 `.tar.gz.sha256`）

---

## 四、缓存目录说明

| 目录 | 存放内容 | 命中与更新规则 |
|---|---|---|
| `deploy/tools/<os>-<arch>/` | 经 SHA-256 验签的 CLI 工具与 `helm-diff` | 按 `<name>-<version>` 与 SHA-256 命中（已 gitignore）；升级改完 [catalog.yaml](catalog.yaml) 后重跑 `download.py` |
| `.cache/charts/` | 上游外部 Chart `.tgz` | 按 [catalog.yaml](catalog.yaml) 中 `sha256` 命中，不匹配自动重拉 |
| `.cache/oci/` | 依赖镜像本地 OCI 缓存 | 按目标架构 digest 复制，缺失时从上游按摘要补齐 |
| `.cache/helm/` | 隔离的 Helm / Helmfile 缓存 | 自动通过 `HELM_*_HOME` 隔离，不污染本机全局目录 |

---

## 五、扩展新服务清单

以新增 `worker` 服务为例（`package.py` 会自动读取 Bake 输出）：

1. 在 `deploy/charts/worker/` 新建 Helm Chart（含 `Chart.yaml` 与 `values.yaml`）。
2. 在 [docker-bake.hcl](../docker-bake.hcl) 添加 `worker` 目标并加入 `default` 组。
3. 在 [catalog.yaml](catalog.yaml) 的 `app.localCharts` 中登记 `worker`。
4. 在 [values.example.yaml](values.example.yaml) 补充注释示例，并在 [helmfile/app.yaml.gotmpl](helmfile/app.yaml.gotmpl) 加入对应 Release。
