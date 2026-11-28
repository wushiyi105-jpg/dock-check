# Dock Check

**给门店和小仓的收货员：签收前把采购单、送货单和现场破损对齐，导出一张可复核的到货差异单。**

Dock Check 不是库存系统。它只解决一个时刻：车到了，货卸在收货台上，签收人要在几分钟内回答「少了什么、多了什么、坏了什么、还有什么没到」。

## 真实样例的结果

内置样例是一张 5 行差异单，采购 140 个基本单位，可用实收 37：

| SKU | 品名 | 采购 | 实收 | 破损 | 可用 | 差异 | 状态 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| A-100 | 抽纸 3 层 | 24 | 24 | 0 | 24 | 0 | 一致 |
| A-200 | 洗手液 500ml | 12 | 10 | 2 | 8 | -4 | 破损 |
| A-300 | 垃圾袋 50L | 4 | 3 | 0 | 3 | -1 | 短少 |
| A-400 | 一次性手套 M | 100 | 0 | 0 | 0 | -100 | 未到货 |
| A-500 | 厨房纸 | 0 | 2 | 0 | 2 | 2 | 未订购 |

A-100 的送货单位是「箱」，箱规 24，换算后 24 包与采购一致；A-200 实收 10 瓶、现场报损 2 瓶，可用 8 瓶。

## 跑起来

```powershell
uv sync --locked
uv run python -m dock_check demo
uv run python -m dock_check web --port 8000
```

打开 `http://127.0.0.1:8000`。数据库默认在 `data/dock-check.db`，可用 `DOCK_CHECK_DB` 指向别处。

CLI 的 `demo` 与 Web 表单调用同一个 `dock_check.app.service.execute`，没有第二套计算。

## 主流程

1. 在工作台粘贴采购单和送货单 CSV，登记破损行（`SKU,数量`，分号分隔多条）。
2. 运行对账：按 SKU 对齐，按箱规换算到基本单位，逐行给出差异和状态。
3. 结果页回看原始输入，导出 CSV 或 Markdown，历史记录可再次打开。

字段要求：

- 采购单：`sku,品名,数量,单位,箱规`。`箱规` 可空，空时按 1。
- 送货单：`sku,品名,数量,单位,破损`。`破损` 列可为空。
- 单位「箱 / 件 / 盒」按采购行箱规换算；「包 / 瓶」等按原数量。
- 重复 SKU、负数、格式不明的破损登记都会被拒绝，并给出可纠正提示。

## 页面

| 页面 | 路径 | 作用 |
| --- | --- | --- |
| 落地页 | `/` | 用途、样例结果、开始入口 |
| 工作台 | `/app` | 今日收货：输入、样例、最近记录 |
| 运行 | `POST /app/run` | 校验并保存一次对账 |
| 记录列表 | `/app/records` | 历史差异单 |
| 记录详情 | `/app/records/{id}` | 逐 SKU 结果、异常、原始输入、导出 |
| 导出 | `/app/records/{id}.csv`、`.md` | 差异 CSV / 可读 Markdown |
| AI 助手 | `/app/assistant` | 把粘贴文本拆成两份表并生成字段草稿 |
| 个人主页 | `/app/me` | 本机身份与偏好 |
| 设置 | `/app/settings` | 显示名、单位、模型配置 |
| 帮助 | `/help` | 数据位置、失败处理、导出说明 |

## AI 边界

助手通过 OpenAI 兼容的 `/chat/completions` 提取字段候选，每条标“待确认”；保存仍走原表单校验。未配置、鉴权失败、限流、超时或 JSON 不合法时保留原文，用户可手填继续；不再用本地规则假装 AI。模型设置页 `/app/settings/ai` 支持保存、替换、删除 Key 和主动测试连接；Key 以 Fernet 密文本机保存，页面只显示末四位。真实模型连接待用户用自己的 Key 验证，CI 不调用第三方模型。

## 工程

- Python ≥3.10，FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer。
- 分层：`domain/reconcile.py` 纯规则；`app/service.py` 用例；`ports/store.py` 契约；`adapters/db.py` SQLite；`iface/` Web 与 CLI。
- `Decimal` 计算，输出转整数基本单位；业务时间存 UTC。
- 测试：`uv run pytest`。
- 迁移：`uv run alembic upgrade head`。

## 已知边界

- 目前按单张采购单 + 单张送货单对账，不做多次送货累计；第二次补货需要另开一张单再核。
- 照片上传入口只在字段层预留，当前版本不存图片。
- 没有多用户登录；这是本地单机版，身份与偏好存 `data/settings.json`。
- 真实用户试用尚未进行，收费只是假设。

## 许可

MIT。作者署名 shiyi。

## 界面证据

以下为本机实跑、Playwright + Chrome 无头截图的真实页面，不是效果图：

![工作台 1280](assets/shots/dock-check-workbench-1280.png)

![结果 390](assets/shots/dock-check-result-390.png)

![工作台 360](assets/shots/dock-check-workbench-360.png)

- 桌面工作台 1280、平板 768、手机 390 / 360 均已跑主流程。
- 结果页、设置页各有一张手机截图，导出与设置保存由测试覆盖。
- 全部截图见 `assets/shots/`。
