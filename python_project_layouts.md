# Python 项目布局选型笔记

根据项目是否作为分发包发布，布局分为**包布局**和**应用布局**两类。

| 场景 | 推荐布局 | 适用对象 |
|---|---|---|
| 发布 Python 分发包（PyPI / 内部库） | `src` 布局 | SDK、公共组件库 |
| 运行独立服务（`package = false`） | 保留应用包目录（如 `app/`） | FastAPI / Web 服务（本项目） |

---

## 一、包布局（分发库）

### 1. `src` 布局（推荐）

```text
my-package/
├── pyproject.toml
├── src/
│   └── my_package/
│       ├── __init__.py
│       ├── module_a.py
│       └── data/
│           └── resource.txt
└── tests/
```

- 源码放在 `src/` 下，与项目根目录多一层隔离。
- 未安装时 `import my_package` 会直接报错，避免测试误导入未安装的本地源码。
- `uv` 默认采用此布局：`uv init --package` 自动生成 `src/`，`module-root` 默认值为 `"src"`。

### 2. 扁平布局（Flat layout，次选）

```text
my-package/
├── pyproject.toml
├── my_package/
│   ├── __init__.py
│   ├── module_a.py
│   └── data/
│       └── resource.txt
└── tests/
```

- 包目录与 `pyproject.toml` 同级，结构更简单，但隔离性弱于 `src` 布局。
- 使用 `uv` 构建时需显式配置：

```toml
[tool.uv.build-backend]
module-root = ""
```

---

## 二、应用布局（独立服务）

适用于不发布分发包的服务型项目。本项目在 `pyproject.toml` 中配置了 `[tool.uv] package = false`。

### 1. 保留应用包目录（推荐，本项目采用）

```text
fastapi-project/
├── pyproject.toml
├── alembic.ini
├── migrations/
├── tests/
└── app/
    ├── __init__.py
    ├── main.py
    ├── config.py
    ├── deps.py
    ├── admin.py        # 可选
    ├── api/
    ├── core/
    ├── models/
    ├── schemas/
    └── services/
```

- `app/` 仅作导入包，不代表需要打包分发。
- 导入路径清晰：`from app.config import settings`。
- 启动入口清晰：`app.main:app`。
- 常见目录名：`app/`、`backend/` 或项目名。

### 2. 无包应用布局（Flat application layout）

将 `app/` 下模块直接放到项目根目录：

```text
fastapi-project/
├── pyproject.toml
├── alembic.ini
├── main.py
├── config.py
├── deps.py
├── admin.py            # 可选
├── api/
├── core/
├── models/
├── schemas/
├── services/
├── migrations/
└── tests/
```

与包布局里的 flat layout 不同，这里没有顶层导入包。若采用此布局，需同步调整：

- 启动入口：`app.main:app` → `main:app`
- 导入路径：`from app.config import settings` → `from config import settings`
- Alembic、Dockerfile、测试与迁移脚本中的所有引用

适合极小型项目；本项目保留 `app/` 目录结构更清晰。
