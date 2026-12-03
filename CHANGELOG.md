# 变更记录

## 0.1.8 · 2026-12-03

- 按 R2 增加可恢复 AI 复核任务：每次模型/工具调用成功即写检查点，进程退出或请求中断后从第一个未完成调用继续，已完成步骤不重复执行；任务支持暂停恢复、取消、幂等键、并发 version 条件写、8 次成功模型调用与 15 分钟预算，配置指纹变化需重新确认。
- 按 R8 在确认页与任务页显示本次请求目的地主机和模型名。
- 版本 0.1.8。

## 0.1.7 · 2026-12-02

- 修复待登记行被当成短少：`line_context` 返回 `pending=true`、`calculated.confirmed=false`、短少 0；`claim_basis` 把待登记行放入 `pending_lines` 并排除出金额汇总。
- 判断、解释和索赔草稿保留「待登记/待核实」提示；生成草稿会追加「尚未盘点，未计入本次短少」，避免把未知数量写成已确认索赔。
- 修复旧页面保存索赔草稿抛 500：现在捕获 `RevisionConflict`，返回 409，保留首个版本和本次编辑内容，用户可在当前 revision 直接再次保存。
- 新增同提交测试：缺失实收的待登记行、明确 `actual=0` 的缺货行、正常部分短少、两客户端旧 revision 保存 409、同一决策器读取真实工具结果后分支。
- 新增 v0.1.7 工具分支证据 `assets/evidence/dock-check-v0.1.7-plan-branches.json`、4 张 UI 截图和复核 Markdown。

## 0.1.6 · 2026-12-02

- 新增一张到货差异单的 AI 复核：判断风险、解释依据、生成可编辑的供应商差异/索赔草稿。
- 规划只允许 `receipt_context`、`discrepancy_lines`、`line_context`、`claim_basis` 四个业务工具和 `finish`；每步读取真实返回后再选下一步，最多 5 步。
- 引用必须定位到 `summary`、`line:<行号>.<字段>`、`unit:<单位>.<字段>` 或 `tool:<步号>`；解析不到的来源降级为待核实，不进入引用表。
- 复核页请求前必须确认发送范围，默认不发照片、签收人、Key 和原始表单；行备注需单独勾选。
- 复核记录可回访，索赔草稿可编辑保存（`expected_revision` 校验）并导出 Markdown；保存不改变原收货单。
- 新增 `docs/AI_CAPABILITIES.md` 和 6 条模拟模型测试；本地 28/28、ruff、mypy 19 源文件 0 问题。

## 0.1.5 · 2026-12-01

- 包级 mypy 清零：修正 `PRODUCT` 推断、送货单嵌套类型和表单上传类型，`uv run mypy dock_check` 18 个源文件 0 问题。
- `.github/workflows/test.yml` 新增 `Mypy` step；`mypy==1.18.2` 加入 dev 依赖，CI 与本地执行同一命令。
- `POST /app/settings` 改为 303 到 `/app/settings?saved=1`，设置页显示「设置已保存；刷新后仍会保留」；移除查询串再打开时提示消失、值保留。
- 顶部导航新增「本机设置」入口；新增桌面和 390 手机的保存、刷新 4 张设置页截图。
- 新增 9 张 v0.1.5 同提交截图和 `assets/evidence/dock-check-v0.1.5-ui.json`、差异 CSV / Markdown；本地 22/22、ruff、mypy、uv lock/sync 通过。

## 0.1.4 · 2026-12-01

- 修复收货摘要把箱、瓶、包、只、卷直接相加的问题：新增 `unit_totals`，按单位分组输出采购 / 送货 / 实收 / 破损 / 可用 / 差异。
- 看板、收货台摘要和打印差异单不再出现跨单位总数；收货台新增「按单位汇总」，桌面表格、390 手机卡片，页面无横向溢出。
- CSV 每行新增 `unit` 列；未订购额外行保留送货单位（A-500 为箱），同一未订购 SKU 出现多个单位时在落库前拒绝。
- 新增单位分组、CSV 单位列、混合单位额外行拒绝和页面单位汇总测试；本地 21/21、ruff 通过。
- 新增 5 张 v0.1.4 同提交截图和 `assets/evidence/dock-check-v0.1.4-units.json`、差异 CSV / Markdown。

## 0.1.3 · 2026-11-30

- 收货工作台从「单张送货单一次对账」改为「一张采购单 + 两张送货单 + 逐行现场登记」；新增 `dock_check/domain/receipts.py` 和 `execute_receipt`。
- 新增 `/app` 今日收货看板、`/app/receipts/{id}` 收货台、逐行 `count`、签收 `finalize`、可打印差异单和 `/media/` 现场照片。
- 箱规换算支持 A-100 整箱、A-400 两批补足、A-600 两批补足；A-200 破损 2 瓶、A-300 短少 1 箱、A-500 未订购、A-700 短少 2 瓶。
- `SqlStore.update` 使用 `BEGIN IMMEDIATE` 校验 revision；旧页面提交返回 409；照片限 JPEG/PNG、5 MB。
- 收货台异常行置顶但保留行号；桌面表格收窄，手机 390 / 360 改为卡片行，保留 44px 以上操作区。
- 新增 6 条收货流程测试；本地 17 passed，ruff 通过；新增 Playwright 截图 / JSON 证据脚本。
- 边界：样例和现场照片是演示数据；真实用户 0；照片只在本地保留，不进 CSV。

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

