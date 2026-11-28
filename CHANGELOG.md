# 变更记录

## 0.1.1 · 2026-11-29

- 新增独立模型设置页 `/app/settings/ai`：OpenAI 兼容 Base URL、模型名、Key；Key 以 Fernet 密文本机保存，页面只显示末四位。
- 保存配置不请求模型；测试连接才发一次最小请求，失败码进页面。
- AI 助手改为真实模型适配器：只提出字段候选，每条标“待确认”；无模型/超时/JSON 错误保留原文，不再用本地规则假装 AI。
- 工作台顶部显示最近处理摘要，并加入“让 AI 帮我填”入口。
- CI 使用 `set -o pipefail`，pytest 失败码不被 `tee` 吞掉；同提交 JUnit 写入 job summary 和公开日志。
- 边界：真实模型连接与真实用户试用仍需你用自己的 Key/真实任务验证；不以开发者 Key 代验。

## 0.1.0 · 2026-11-28

- 首个可运行版本：采购单 / 送货单 CSV 对账，含箱规换算、破损登记、短少 / 多送 / 未到货 / 未订购。
- Web 工作台、记录列表与详情、CSV / Markdown 导出、AI 字段草稿、设置与帮助页。
- CLI：`python -m dock_check web`、`python -m dock_check demo`。
- SQLite 持久化与 Alembic 初始迁移。
- 规则与 Web 测试 7 条。
