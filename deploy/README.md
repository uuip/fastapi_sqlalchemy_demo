# FastAPI Demo 离线安装与升级

每个集群使用一个 `honey` 命名空间和一个 `fastapi-demo` Helm Release。安装和升级使用同一条命令，现场配置放在解压目录之外。

## 首次安装前

- 操作机需有 Bash、Docker 28+、Helm 3.19、kubectl、yq v4（Mike Farah）和 sha256sum。确认 `kubectl config current-context` 指向目标集群。
- 选择与目标节点架构相同的离线包。在内网仓库准备好项目，在操作机执行 `docker login`，确保节点有拉取权限。容器运行时需信任仓库证书。导入会更新本地同名镜像标签。
- 准备 `honey` 命名空间和支持动态供给的默认 StorageClass。Collector 申请 2Gi 存储。`service.nodePort` 默认为 30080，如需修改，请从目标集群允许的 NodePort 范围内选择未占用的端口。
- 提前在 `honey` 创建 `backend-secret`，包含 `DB_URL` 和至少 32 字节的 `SECRET_KEY`。数据库账号须能连接 PostgreSQL 的 `postgres` 维护库，缺少目标库或 schema 时还需创建权限。密钥不要放进 values 文件。
- 首次使用时复制 `config/values.example.yaml` 到现场目录，例如 `/etc/fastapi-demo/values.yaml`。将 `registry` 改为内网仓库域名或主机加端口，可带项目路径，例如 `harbor.example.local/demo`，省略协议及末尾斜杠。仅添加现场需要覆盖的配置。普通环境变量放在 `env` 下，键用大写，值用字符串。`DB_URL`、`SECRET_KEY` 和 `OTEL_*` 由部署模板管理。

## 安装或升级

升级前备份数据库，确认新包的 Alembic 迁移链包含现场当前版本。涉及改名、删列等不兼容变更时先停写并安排维护窗口。存储容量使用整数 Gi，至少 2Gi。扩大已有 PVC 前确认 StorageClass 支持扩容，不能缩容。

在新包的解压目录执行，保留原有现场配置。

```sh
./install.sh -f /etc/fastapi-demo/values.yaml
```

脚本校验文件、检查配置和 Secret、将镜像推送到内网仓库，再调用 Helm。每次安装或升级先运行迁移 Job，成功后清理 Job 并部署服务。使用新包的默认值和现场覆盖值。升级期间请勿并行执行。

```sh
helm status fastapi-demo -n honey
kubectl -n honey get deployment,pvc
kubectl get --raw /api/v1/namespaces/honey/services/backend:80/proxy/health
```

预期 Release 为 `deployed`，后端和 Collector 全部就绪，`otel-data` 已绑定，健康检查返回 `{"ok":true}`。

## 故障处理

迁移失败会阻止本次服务更新。重试会清理上一次的迁移 Job，请先保留日志，确认任务已结束并排除错误。等待超时后任务仍可能运行。

```sh
kubectl -n honey describe job backend-migration
kubectl -n honey logs job/backend-migration
helm history fastapi-demo -n honey
```

Helm 回滚不会撤销数据库变更。已有 kubectl 部署需先核对资源归属并规划接管，避免删除 `otel-data` 或直接卸载导致数据丢失。
