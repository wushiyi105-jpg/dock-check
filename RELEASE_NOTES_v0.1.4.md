# Dock Check v0.1.4

这是一次单位汇总修复补丁：收货单不再把箱、瓶、包、只、卷加成一个没有意义的总数。

## 这版改了什么

- `receipts.py` 新增 `unit_totals`，按单位分组统计采购、送货、实收、破损、可用和差异；`summary` 改为「按单位 采购/实收/可用」。
- 看板、收货台和打印差异单全部显示单位；旧版「采购 157、实收 156」这类跨单位总数已移除。
- 收货台新增「按单位汇总」：桌面为表格，390 手机为卡片；单位卡片的实收、破损、可用、差异都在首屏可见，不依赖横向滚动。
- CSV 每行新增 `unit` 列；未订购额外行保留实际送货单位，样例 A-500 为 2 箱，不再写成 2 件。
- 同一未订购 SKU 如果出现多个单位，建单前返回明确错误，不静默相加。
- 打印表每列的破损、可用、差异都带单位；签收后仍可打印带签收信息的差异单。

## 本机验证

- `uv run ruff check .`：通过。
- `uv run pytest -q`：**21 passed**，本地 JUnit 21/21、0 失败/0 错误/0 跳过，最近一次 1.592s。
- 样例：8 行、2 张送货单、5 个单位分组；包 30/30/30、瓶 20/18/16（破损 2）、箱 4/5/5、只 100/100/100、卷 3/3/3；异常 4 行。
- 实际 HTTP：`/app/receipts/{id}` 200；CSV 200，表头含 `unit`，8 行都有单位；Markdown 200。
- 证据 JSON：`assets/evidence/dock-check-v0.1.4-units.json`，含 5 张截图的视口、尺寸和 SHA-256，桌面 `doc/body=1280`、手机 `doc/body=390`。
- 截图：`assets/shots/dock-check-v0.1.4-workbench-1280.png`、`receipt-1280.png`、`signed-1280.png`、`print-1280.png`、`receipt-390.png`。

## 边界

- 样例与现场照片仍是种子 / 演示数据，不是客户单据。
- 真实用户 0，真实模型 0；未做真实运营商弱网、Safari / 旧安卓真机。
- v0.1.3 的 12 张截图和 `dock-check-v0.1.3-ui.json` 保留为基线，不冒充 v0.1.4 同提交截图。
- 本机无 Docker；本仓本轮只走 GitHub Actions 测试与 Release 资产，不宣称 Docker 镜像验证。

## 资产

- `assets/evidence/dock-check-v0.1.4-units.json`：单位汇总、CSV 行、截图与宽度证据。
- `assets/evidence/dock-check-v0.1.4-diff.csv` / `.md`：本次样例的差异单。
- `scripts/capture_units_v014.py`：复现脚本（需 Playwright 解释器）。
