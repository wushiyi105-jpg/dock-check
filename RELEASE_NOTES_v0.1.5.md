# Dock Check v0.1.5

这是一次设置保存与包级类型检查补丁：设置页保存后给出可见回执，刷新后值仍保留；包级 mypy 进入 CI。

## 这版改了什么

- `POST /app/settings` 改为 **303** 到 `/app/settings?saved=1`，设置页显示「设置已保存；刷新后仍会保留」；去掉查询串再打开时提示消失，显示名和单位保留。
- 顶部导航新增「本机设置」，桌面和 390 手机都能直接进入；保存仍只写本机 `data/settings.json`。
- 修正 `PRODUCT`、送货单嵌套结构和表单上传类型，`uv run mypy dock_check` 从 16 个错误降到 **18 个源文件 0 问题**。
- `.github/workflows/test.yml` 新增 `Mypy` step；`mypy==1.18.2` 进入 dev 依赖，CI 与本地执行同一命令。
- 新增 4 张设置页截图（桌面/手机 × 保存/刷新）和 5 张同提交收货流程截图，共 9 张；新增 `assets/evidence/dock-check-v0.1.5-ui.json`。

## 本机验证

- `uv run ruff check .`：通过。
- `uv run mypy dock_check`：Success，18 个源文件 0 问题。
- `uv run pytest -q`：**22 passed**，本地 JUnit 22/22、0 失败/0 错误/0 跳过，1.910s。
- `uv lock --check`、`uv sync --locked`：通过；`uv.lock` 使用 PyPI 源，Aliyun 计数 0。
- 主分支 CI：run `46615620318` / job `142531811648`，success；`Mypy` step success，pytest step success，JUnit **22/22**、0 失败/0 错误/0 跳过，1.733s；artifact `15470851026`，ZIP SHA-256 `325fb0fe98102d0f2c6f7b733fb5bf021272e051c5da171111ed69b3d862f266`。
- 设置页：桌面保存 POST 303，URL `?saved=1`，提示可见；去掉查询串重开，提示消失、值保留。手机 390 同样通过，`inner=doc=body=390`。
- 样例：8 行、2 张送货单、5 个单位分组；包 30/30/30、瓶 20/18/16（破损 2）、箱 4/5/5、只 100/100/100、卷 3/3/3；CSV 8 行都有 `unit`，A-500 为箱。
- 截图：`assets/shots/dock-check-v0.1.5-settings-saved-1280.png`、`settings-refreshed-1280.png`、`settings-saved-390.png`、`settings-refreshed-390.png`、`workbench-1280.png`、`receipt-1280.png`、`signed-1280.png`、`print-1280.png`、`receipt-390.png`。

## 边界

- 样例与现场照片仍是种子 / 演示数据，不是客户单据。
- 真实用户 0，真实模型 0；设置页只保存显示名和默认单位，没有保存真实模型 Key。
- 没有 coverage 报告；本机无 Docker，本轮不宣称 Docker 镜像验证。
- v0.1.4 的 5 张单位截图和 v0.1.3 的 12 张基线截图保留为历史证据，不冒充 v0.1.5 同提交截图。
- 本轮不标「可复验」，不调用逐仓审核脚本；是否通过由审核人判断。

## 资产

- `assets/evidence/dock-check-v0.1.5-ui.json`：设置保存/刷新、单位汇总、CSV、打印和 9 张截图的尺寸/哈希。
- `assets/evidence/dock-check-v0.1.5-ci.json`：本地与 CI 的 ruff / mypy / pytest / artifact 记录。
- `assets/evidence/dock-check-v0.1.5-diff.csv` / `.md`：本次样例的差异单。
- `scripts/capture_settings_v015.py`：复现脚本（需 Playwright 解释器）。
