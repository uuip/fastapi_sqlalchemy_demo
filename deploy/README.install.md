# 离线安装与升级指南

本指南面向离线现场运维人员。

目标环境是无外网、无 Docker、无 Python 的 Linux 跳板机，用于安装和升级 `deps` 与 `app` 离线包。

```text
首次部署：校验压缩包 ─▶ 登录 Harbor ─▶ 准备 site.yaml ─▶ 安装 deps（PG + OTel）─▶ 安装 app（后端 + 前端）
日常升级：校验压缩包 ─▶ 上传新版 app 包 ─▶ 执行 install.sh -f site.yaml（不触碰数据库与 OTel）
```

---

## 一、现场前置条件

| 维度 | 要求 |
|---|---|
| **跳板机** | 与离线包同架构的 Linux，已配好 `kubectl`（有效 kubeconfig）。 |
| **系统命令** | 需具备 `bash`、`tar`、`sha256sum`、`od`、`xargs`、`tr`。无需 Docker、Python、Helm 或 Helmfile。 |
| **内网 Harbor** | 提前建好目标项目（如 `harbor.example.local/demo`）。跳板机与工作节点均已信任证书并具备推拉权限。 |
| **Kubernetes** | 版本 **1.29+**（CloudNativePG 要求）。集群需有默认 StorageClass，或在 `site.yaml` 中显式指定。 |
| **节点规模** | 生产建议至少 3 个工作节点。单节点验证时，将 `postgresql.antiAffinityType` 设为 `preferred`。 |

> 跳板机证书可放入 `/etc/ssl/certs`，或通过 `SSL_CERT_FILE` 指定。

---

## 二、准备现场配置（`site.yaml`）

将包内的 `config/values.example.yaml` 复制到包外持久目录（例如 `/etc/fastapi-demo/site.yaml`）。

`deps` 与 `app` 共用这一份配置。首次部署只需修改 `registry`：

```yaml
registry: harbor.example.local/demo
```

`registry` 格式要求：

- 填写完整域名、IP 或带端口的主机名，后接项目路径。
- 去掉 `http://` / `https://` 与末尾斜杠。
- 不要写 `harbor/demo` 这类短主机名，脚本会拦截。

### 常用可调项

按需取消注释 `values.example.yaml` 中对应字段。仅改单项时，同级其余字段沿用默认值。

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `namespace` | `honey` | 业务命名空间（唯一配置入口） |
| `postgresql.operatorNamespace` | `cnpg-system` | CNPG Operator 所在命名空间 |
| `postgresql.instances` | `3` | PostgreSQL 实例数 |
| `postgresql.antiAffinityType` | `required` | 节点反亲和策略，单节点改为 `preferred` |
| `postgresql.storageSize` | `10Gi` | 数据库卷大小（正数 Quantity） |
| `postgresql.storageClass` | `""` | 数据库 StorageClass，留空用默认 |
| `otel.storageClass` | `""` | OTel 卷 StorageClass（卷大小固定 `4Gi`） |
| `otel.resources` | `100m/128Mi` ~ `500m/512Mi` | OTel Collector 资源配额，设为 `null` 可取消 |
| `backend.dbSecret` | `demo-pg-app` / `uri` | 数据库连接 Secret 名称与键名 |
| `backend.existingSecret` | `backend-secret` | 存放 `SECRET_KEY` 的 Secret 名称 |
| `backend.env` | `{}` | 追加业务环境变量（勿覆写 `DB_URL`、`SECRET_KEY`、`OTEL_*`） |
| `frontend.service` | `NodePort` / `30080` | 改为 `ClusterIP` 时自动省略 `nodePort` |

### 配置注意事项

- **镜像不可覆盖**：组件镜像由包内 `release.yaml` 按 `@sha256` 锁定，无需在 `site.yaml` 配置。
- **命名空间归属**：`deps` 会自动创建业务命名空间与 Operator 命名空间；`app` 仅在既有命名空间内操作。
- **安全基线**：前后端、迁移 Job 与 OTel Collector 均满足 Kubernetes `restricted` Pod 安全标准。
- **PostgreSQL 变更**：
  - 改配置不会自动迁移已有数据或更改属主。
  - 升级主版本会触发 CNPG 停机原地升级（`pg_upgrade`），升级前务必备份。
  - 跨主版本降级会被 CNPG webhook 拒绝。
  - 卸载 `fastapi-demo-postgres` 时，Cluster 与数据卷默认保留（`helm.sh/resource-policy: keep`）。
- **密钥保护**：
  - 切勿把密钥明文写入 `site.yaml`。
  - 首次安装自动生成随机 `SECRET_KEY`（至少 32 字节），已有 Secret 不会覆盖。
  - 若 `Deployment/backend` 已存在但密钥 Secret 缺失，脚本会中止以防误刷密钥。
- **旧版 OTel 卷升级**：升级前先删掉 `site.yaml` 里的 `otel.storageSize`。旧卷小于 `4Gi` 需确认支持在线扩容；大于 `4Gi` 需先迁移数据。

---

## 三、安装与升级

### 1. 首次部署（先 `deps`，后 `app`）

```sh
# 1. 校验并安装 deps 包
sha256sum -c fastapi-demo-deps-0.2.0-linux-amd64.tar.gz.sha256
tar -xzf fastapi-demo-deps-0.2.0-linux-amd64.tar.gz
# 登录 Harbor（只填域名，不含项目路径；已 docker login 可自动复用）
./fastapi-demo-deps-0.2.0-linux-amd64/bin/regctl registry login harbor.example.local
./fastapi-demo-deps-0.2.0-linux-amd64/install.sh -f /etc/fastapi-demo/site.yaml

# 2. 校验并安装 app 包
sha256sum -c fastapi-demo-app-0.2.0-linux-amd64.tar.gz.sha256
tar -xzf fastapi-demo-app-0.2.0-linux-amd64.tar.gz
./fastapi-demo-app-0.2.0-linux-amd64/install.sh -f /etc/fastapi-demo/site.yaml
```

> `site.yaml` 未写 `namespace` 时，默认使用 `honey`。

### 2. 日常业务升级（只需新版 `app` 包）

```sh
sha256sum -c fastapi-demo-app-0.2.1-linux-amd64.tar.gz.sha256
tar -xzf fastapi-demo-app-0.2.1-linux-amd64.tar.gz
./fastapi-demo-app-0.2.1-linux-amd64/install.sh -f /etc/fastapi-demo/site.yaml
```

### 3. 安装脚本执行流程

1. **前置检查**：校验二进制架构与主机匹配，核对 `registry` 格式，锁定当前 `kubectl` context 并预渲染模板。
2. **同步镜像**：4 并发执行 `regctl image copy` 推送包内 OCI 镜像，已存在的层和清单自动跳过。
3. **增量发布**：通过 `helmfile apply` 只升级有变化的 Release（超时 600 秒）。例如只改前端，不会重启后端或重跑迁移。
4. **就绪等待**：`deps` 安装后会额外等待 PostgreSQL 集群进入 `Ready`。

### 4. 更换数据库连接

- **切外部数据库**：修改 `site.yaml` 中的 `backend.dbSecret`（`name` / `key`），完成备份与数据迁移后再升级 `app`。
- **轮换密码或参数**：直接更新对应 Secret，再手动滚动重启 `Deployment/backend` 并验证读写。后续升级时迁移 Job 会自动读取最新 `DB_URL`。

---

## 四、验收与回滚

```sh
# 1. 查看 Helm Release
./fastapi-demo-app-0.2.0-linux-amd64/bin/helm list -n honey
./fastapi-demo-app-0.2.0-linux-amd64/bin/helm list -n cnpg-system

# 2. 查看集群资源（PG 实例、OTel、前后端）
kubectl -n honey get cluster,deploy,pod,pvc,svc

# 3. 经前端 Nginx 代理检查接口
kubectl get --raw /api/v1/namespaces/honey/services/frontend:80/proxy/api/health
kubectl get --raw /api/v1/namespaces/honey/services/frontend:80/proxy/api/books

# 4. 回滚应用 Release（注意：不会撤销已执行的数据库迁移）
./fastapi-demo-app-0.2.0-linux-amd64/bin/helm history fastapi-demo-backend -n honey
./fastapi-demo-app-0.2.0-linux-amd64/bin/helm rollback fastapi-demo-backend <REVISION> -n honey
```
