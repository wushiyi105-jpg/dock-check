# AGENTS

本仓遵守 `docs/PRODUCT_STANDARD.md`（复制自《新项目立项与商用交付标准 v1.3》）。

- 业务规则只在 `dock_check/domain/` 的纯函数里；Web、CLI、导出共用 `dock_check/app/service.py`。
- 不把模型输出直接写入正式记录；助手先给字段草稿，用户确认后再走原表单。
- 任何第三方参考只记录思路，不复制代码、历史或整套界面。
- 提交前：`uv run ruff check .`、`uv run pytest`。
