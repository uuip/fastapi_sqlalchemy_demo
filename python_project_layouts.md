# Python 包布局与 FastAPI 应用布局

## 一、包布局

适用于需要构建、安装或发布的 Python 分发包（distribution package）。

### 1. src 布局（推荐）

```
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

- 源码放在 `src/` 下，多一层隔离
- 避免开发时误导入未安装的本地源码（未安装时 `python -c "import my_package"` 会报错，而扁平布局会直接导入成功）
- **uv 默认采用此布局**：`uv init --package` 默认生成 `src` 布局，`uv build-backend` 的 `module-root` 默认值也是 `"src"`

### 2. 扁平布局（Flat layout，次选）

```
my-package/
├── pyproject.toml
├── my_package/
│   ├── __init__.py
│   ├── module_a.py
│   └── data/
│       └── resource.txt
└── tests/
```

- 包目录与 `pyproject.toml` 同级
- 结构更简单，但隔离性弱于 `src` 布局
- uv 也支持此布局，但需显式配置：

```toml
[tool.uv.build-backend]
module-root = ""
```

---

## 二、应用布局

适用于只作为服务运行、不发布为分发包的项目。本项目配置 `[tool.uv] package = false` 即属此类。

### 1. 保留应用包目录（推荐）

```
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

- 顶层目录（本项目为 `app/`）仅用作导入包（import package），不代表需要发布为分发包
- 导入路径清晰：`from app.config import settings`
- 启动入口清晰：`app.main:app`
- FastAPI 项目常用目录名：`app/`、`backend/` 或项目名

### 2. 无包应用布局

也可将 `app/` 下的内容直接提到项目根目录：

```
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

这种结构称为 **flat application layout**，与包布局里的 flat layout 不同——这里没有顶层导入包，模块直接位于根目录。若采用此布局，需同步调整：

- 启动入口：`app.main:app` → `main:app`
- 导入语句：`from app.config import settings` → `from config import settings`
- Alembic、Dockerfile、测试及迁移脚本中的导入路径

这种布局适合小型应用；本项目更适合保留应用包目录。
