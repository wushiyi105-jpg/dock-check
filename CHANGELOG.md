# 变更记录

## 0.1.0 · 2026-11-28

- 首个可运行版本：采购单 / 送货单 CSV 对账，含箱规换算、破损登记、短少 / 多送 / 未到货 / 未订购。
- Web 工作台、记录列表与详情、CSV / Markdown 导出、AI 字段草稿、设置与帮助页。
- CLI：`python -m dock_check web`、`python -m dock_check demo`。
- SQLite 持久化与 Alembic 初始迁移。
- 规则与 Web 测试 7 条。
