# Dock Check

**给门店和小仓的收货员：签收前把采购单、两次送货单和现场破损对齐，逐行登记实收，最后锁定一张可复核的到货差异单。**

Dock Check 不是库存系统。它只解决一个时刻：车到了，货卸在收货台上，签收人要在几分钟内回答「少了什么、多了什么、坏了什么、还有什么没到」，并且让没有参与收货的人也能看懂这张差异单。

## 真实样例的结果

内置样例是一张 **8 行、2 张送货单** 的差异单。采购和实收按单位分开：包 30/30、瓶 20/18（破损 2 → 可用 16）、箱 4/5、只 100/100、卷 3/3；异常 4 行，未订购 1 行。不同单位不再相加成一个总数。

| SKU | 品名 | 单位 | 采购 | 送货 | 实收 | 破损 | 可用 | 差异 | 状态 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| A-100 | 抽纸 3 层 | 包 | 24 | 24 | 24 | 0 | 24 | 0 | 一致 |
| A-200 | 洗手液 500ml | 瓶 | 12 | 12 | 12 | 2 | 10 | -2 | 破损 |
| A-300 | 垃圾袋 50L | 箱 | 4 | 3 | 3 | 0 | 3 | -1 | 短少 |
| A-400 | 一次性手套 M | 只 | 100 | 100 | 100 | 0 | 100 | 0 | 一致 |
| A-500 | 厨房纸 | 箱 | 0 | 2 | 2 | 0 | 2 | +2 | 未订购 |
| A-600 | 咖啡杯 8oz | 包 | 6 | 6 | 6 | 0 | 6 | 0 | 一致 |
| A-700 | 洗洁精 1L | 瓶 | 8 | 6 | 6 | 0 | 6 | -2 | 短少 |
| A-800 | 保鲜膜 30cm | 卷 | 3 | 3 | 3 | 0 | 3 | 0 | 一致 |

这张样例刻意覆盖四种真实麻烦：

- **箱规换算**：A-100 送货 1 箱，箱规 24，换算后 24 包；A-400 两批各 8 盒 + 2 盒，每盒 10 只，合计 100 只；A-600 两批 4 包 + 2 包补足 6 包。
- **破损**：A-200 实收 12 瓶，现场报损 2 瓶，可用 10 瓶；破损不和短少混在一起算。
- **短少 / 多送 / 未订购**：A-300 采购 4 箱只到 3 箱；A-700 采购 8 瓶只到 6 瓶；A-500 采购单没有这一行，送货单却送了 2 箱。
- **行号保留**：异常行会排到最上面，但原始行号仍留在单上；A-500 作为额外行追加，不冒充采购行。

## 跑起来

```powershell
uv sync --locked
uv run python -m dock_check demo
uv run python -m dock_check web --port 8000
```

打开 `http://127.0.0.1:8000`。数据库默认在 `data/dock-check.db`，可用 `DOCK_CHECK_DB` 指向别处；现场照片存在 `data/photos/<记录ID>/`，不进数据库、不进 CSV。

CLI 的 `demo` 与 Web 的收货台调用同一套 `dock_check.domain.receipts`，没有第二套计算。

## 主流程

1. 在 `/app` 点「用这张样例开始收货」，或展开「导入自己的采购单和送货单」。
2. 一张采购单必填；两张送货单可只填一张。建立后进入逐行收货台，异常行置顶。
3. 每一行单独登记实收、破损、备注和现场照片；每行保存都会刷新 revision。另一张旧页面再提交会得到 409，不会覆盖新数据。
4. 所有行登记完后，填签收人并锁定；锁定后不可再改行，但 CSV、Markdown 和打印差异单仍可导出。

字段要求：

- 采购单：`sku,品名,数量,单位,箱规`。`箱规` 可空，空时按 1。
- 送货单 1 / 2：`sku,品名,数量,单位,破损,备注`。`破损`、`备注` 可空。
- 现场实收：`sku,数量`，分号或换行分隔多条；必须按基本单位登记。
- 破损登记：`sku,数量`，分号或换行分隔多条；破损不能大于实收。
- 单位「箱 / 件 / 盒」按采购行箱规换算；「包 / 瓶」等按原数量。
- 重复 SKU、负数、坏表头、未登记完就签收，都会被拒绝，并指出具体行。

## 页面

| 页面 | 路径 | 作用 |
| --- | --- | --- |
| 落地页 | `/` | 用途、8 行样例、开始入口 |
| 今日收货 | `/app` | 样例、未签收 / 已签收列表、导入 |
| 建立样例 | `POST /app/sample` | 从种子建立一张待签收单 |
| 导入单据 | `POST /app/import` | 采购单 + 两张送货单建单 |
| 收货台 | `/app/receipts/{id}` | 异常行置顶、逐行实收 / 破损 / 照片 |
| 登记一行 | `POST /app/receipts/{id}/count` | 校验 revision、落库、照片 |
| 签收锁定 | `POST /app/receipts/{id}/finalize` | 全行登记后锁定签收人 |
| 打印差异单 | `/app/receipts/{id}/print` | 浏览器打印，含签收人 / 时间 / 备注 |
| 记录列表 | `/app/records` | 所有开单和已签收记录 |
| 导出 | `/app/records/{id}.csv`、`.md` | 差异 CSV / 可读 Markdown |
| 现场照片 | `/media/{record_id}/{filename}` | 只允许本记录引用的 JPG/PNG，5 MB 内 |
| 旧入口 | `/app/run` | v0.1.1 单次对账兼容，旧记录仍可打开 |
| AI 助手 | `/app/assistant` | 把粘贴文本拆成字段草稿，不代替现场实收 |
| AI 复核 | `/app/receipts/{id}/review` | 判断风险、解释依据、生成可编辑索赔草稿、查看工具轨迹 |
| 复核记录 | `/app/reviews/{id}`、`.md` | 回访、编辑保存和导出复核产物 |
| 本机设置 | `/app/settings` | 显示名、默认单位；保存后回到 `?saved=1` |
| 模型设置 | `/app/settings/ai` | OpenAI 兼容 Base URL、模型名、Key 掩码与连接测试 |
| 帮助 | `/help` | 数据位置、失败处理、导出说明 |

## 与 v0.1.1 的差别

- 从「单张采购单 + 单张送货单、一次算完」改成「一张采购单 + 两张送货单 + 逐行现场登记」。
- 新增 `dock_check/domain/receipts.py`；旧 `domain/reconcile.py` 保留，老记录和旧入口不失效。
- SQLite `SqlStore.update` 用 `BEGIN IMMEDIATE` 校验 revision；不相符抛 `RevisionConflict`，Web 给 409。
- 现场照片写本地 `data/photos/`，校验 JPEG/PNG magic 和 5 MB 上限；CSV 只写文件名，不复制照片。
- 收货台、打印页、今日看板三套模板重写；异常行始终在最上面，行号保留。

## AI 边界

助手通过 OpenAI 兼容的 `/chat/completions` 提取字段候选，每条标「待确认」；保存仍走收货台校验。未配置、鉴权失败、限流、超时或 JSON 不合法时保留原文，用户可手填继续；不再用本地规则假装 AI。模型设置页 `/app/settings/ai` 支持保存、替换、删除 Key 和主动测试连接；Key 以 Fernet 密文本机保存，页面只显示末四位。真实模型连接待用户用自己的 Key 验证，CI 不调用第三方模型。

v0.1.6 新增一张单的 AI 复核：模型读取单据摘要和工具计算结果，先判断风险，再解释依据，最后生成可编辑的供应商差异/索赔草稿。规划只允许 `receipt_context`、`discrepancy_lines`、`line_context`、`claim_basis` 四个业务工具和 `finish`；每一步都把真实返回放回历史，再决定下一步。引用必须定位到 `line:`、`unit:`、`tool:` 或 `summary`，解析不到就不当事实。发送前必须勾选发送范围，默认不发照片、签收人、Key 和原始表单。完整方案见 `docs/AI_CAPABILITIES.md`。

v0.1.7 修复复核边界：`actual` 缺失的行保持「待登记」，`line_context` 不计算短少，`claim_basis` 把待登记行单独列出且不计入索赔；判断、解释和草稿保留「待核实」。旧页面保存草稿现在返回 409，首版不被覆盖，本次编辑会挂回当前 revision 供用户再次保存。

## 工程

- Python ≥3.10，FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer。
- 分层：`domain/receipts.py` 纯规则；`app/service.py` 用例；`ports/store.py` 契约；`adapters/db.py` SQLite；`iface/` Web 与 CLI。
- `Decimal` 计算，输出转整数基本单位；业务时间存 UTC。
- 测试：`uv run pytest`；当前 31 条，覆盖种子、两次送货、破损 / 短少 / 未订购、单位分组、设置保存、照片、409、签收、坏导入，以及 AI 复核的发送确认、工具轨迹、来源解析、待登记行、草稿冲突恢复和工具结果分支。
- 类型检查：`uv run mypy dock_check`；19 个源文件 0 问题，CI 的 `Mypy` step 与本地同命令。
- 迁移：`uv run alembic upgrade head`。

## 已知边界

- 内置样例是生成的种子数据，不是客户单据；照片是演示用图，不是真实仓库现场。
- 当前只接受一张采购单 + 最多两张送货单；第三次补送需要另开一张单。
- 没有多用户登录；这是本地单机版，身份与偏好存 `data/settings.json`。
- 真实用户试用尚未进行，收费只是假设；不宣称已有付费客户。

## 界面证据

以下为本机实跑、Playwright + Edge 无头截图，不是效果图：

![今日收货 1280](assets/shots/dock-check-v0.1.5-workbench-1280.png)

![收货台 1280](assets/shots/dock-check-v0.1.5-receipt-1280.png)

![签收后 1280](assets/shots/dock-check-v0.1.5-signed-1280.png)

![打印差异单 1280](assets/shots/dock-check-v0.1.5-print-1280.png)

![手机收货台 390](assets/shots/dock-check-v0.1.5-receipt-390.png)

![桌面设置保存](assets/shots/dock-check-v0.1.5-settings-saved-1280.png)

![AI 复核桌面 1280](assets/shots/dock-check-v0.1.6-review-1280.png)

![待登记行复核 1280](assets/shots/dock-check-v0.1.7-review-pending-1280.png)

![旧页面保存 409 1280](assets/shots/dock-check-v0.1.7-review-conflict-409-1280.png)

![冲突恢复后 1280](assets/shots/dock-check-v0.1.7-review-recovered-1280.png)

![AI 复核手机 390](assets/shots/dock-check-v0.1.6-review-390.png)

![待登记行复核手机 390](assets/shots/dock-check-v0.1.7-review-pending-390.png)

![手机设置刷新](assets/shots/dock-check-v0.1.5-settings-refreshed-390.png)

- 桌面 1280、手机 390 均已跑样例主流程；单位汇总桌面为表格、手机为卡片，页面级 `scrollWidth` 等于视口。
- 设置页保存返回 303 到 `/app/settings?saved=1`，显示「设置已保存」；移除查询串再打开，提示消失、值和单位仍保留。桌面与 390 手机各有保存、刷新两张截图。
- 全部截图与 CSV / Markdown / UI 复算 JSON 见 `assets/shots/`、`assets/evidence/dock-check-v0.1.7-review-ui.json`；v0.1.6、v0.1.5、v0.1.4 和 v0.1.3 的历史证据保留未删。

## 许可

MIT。

## 作者

罗之之 · GitHub [@wushiyi105-jpg](https://github.com/wushiyi105-jpg) · 15071889700
