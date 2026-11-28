# 参考记录

本仓没有 fork、没有导入第三方 Git 历史、没有复制整套业务代码或界面。以下只记录查阅到的任务结构和工程做法。

## 1. ERPNext · 采购收货

- 仓库：https://github.com/frappe/erpnext
- 查阅位置：`erpnext/stock/doctype/purchase_receipt/` 与 `erpnext/stock/doctype/purchase_receipt_item/`（2026-11-28，默认分支快照）。
- 许可：GPL-3.0。
- 借鉴：把「采购行」和「实际收货行」分开；收货差异不是库存数量本身，而是两个数量口径的对照；单位换算必须显式记录。
- 本仓实现：`OrderLine` / `CountLine` / `Discrepancy` 的职责压到 `domain/reconcile.py` 的数据结构里，不复用其字段、页面或代码。差异状态只保留本仓需要的五种。

## 2. FastAPI 官方全栈项目 · 工程结构

- 仓库：https://github.com/fastapi/full-stack-fastapi-template
- 查阅位置：`backend/app/api/`、`backend/app/tests/`、`.github/workflows/`（2026-11-28，默认分支快照）。
- 许可：MIT。
- 借鉴：路由只做输入装配，业务放到独立层；测试按 API 行为跑；CI 先锁依赖再跑静态检查和测试。
- 本仓实现：按 `domain/app/ports/adapters/iface` 分层，测试用临时 SQLite，CI 用 `uv sync --locked`。

## 依赖许可

- FastAPI（MIT）、Uvicorn（BSD-3-Clause）、Jinja2（BSD-3-Clause）、SQLAlchemy（MIT）、Alembic（MIT）、Pydantic（MIT）、Typer（MIT）。
- 无第三方图片、字体或数据集。界面使用系统字体。
