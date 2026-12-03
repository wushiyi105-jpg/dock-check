# UI 证据

本仓 v0.1.3 的 12 张真实浏览器截图，均由 Playwright 驱动 Edge 无头模式、按 CSS 视口尺寸截取；同一记录由 `/app/sample` 建立，照片走 `/count`，签收走 `/finalize`。

| 文件 | 视口 | 页面 |
| --- | --- | --- |
| `assets/shots/dock-check-v0.1.3-landing-1280.png` | 1280×900 | 落地页；样例异常行 6 列 |
| `assets/shots/dock-check-v0.1.3-workbench-1280.png` | 1280×900 | 今日收货；样例卡 |
| `assets/shots/dock-check-v0.1.3-receipt-1280.png` | 1280×900 | 收货台；8 行、4 异常、revision 1 |
| `assets/shots/dock-check-v0.1.3-counted-1280.png` | 1280×900 | 现场照片 + A-100 改为 23 后；5 异常、revision 3 |
| `assets/shots/dock-check-v0.1.3-stale-409-1280.png` | 1280×900 | 旧页面提交；409「页面已更新（3）」 |
| `assets/shots/dock-check-v0.1.3-signed-1280.png` | 1280×900 | 签收后；revision 4，签收人 / 备注 |
| `assets/shots/dock-check-v0.1.3-print-1280.png` | 1280×900 | 打印差异单；8 行 + 签收信息 |
| `assets/shots/dock-check-v0.1.3-workbench-390.png` | 390×844 | 今日收货 |
| `assets/shots/dock-check-v0.1.3-receipt-390.png` | 390×844 | 收货台；卡片行、照片入口、44px+ 按钮 |
| `assets/shots/dock-check-v0.1.3-signed-390.png` | 390×844 | 已签收；锁定的卡片 |
| `assets/shots/dock-check-v0.1.3-workbench-360.png` | 360×800 | 今日收货 |
| `assets/shots/dock-check-v0.1.3-import-error-390.png` | 390×844 | 只填单号就建单；采购单为空 400 |

## 已核对的交互

- 样例建单是 8 行、2 张送货单、采购 157、实收 156、破损 2、可用 154；异常 4 行（破损 / 未订购 / 短少）。
- 照片写入 `data/photos/<record_id>/2.jpg`，页面出现「现场照片」；`/media/...` HTTP 200，大小 94,677 bytes。
- A-100 从 24 改为 23 后，异常从 4 变 5，revision 1 → 3；旧页面用 revision 1 提交得到 409，不覆盖。
- 签收后 revision 4，签收人「收货员 罗之之」、备注「短少已拍照，等供应商补送」；重复签收 409。
- CSV 200，9 行（含表头），包含 A-500；SHA-256 `dec7eddc82f0773fa5c699f4999247b5d97707456bb12dad56ab85cf131a4d66`。
- 手机 390 / 360 不横向滚动整张表；每行卡片、实收 / 破损输入框 46px 高。
- 坏导入（只填单号）返回 400「采购单为空」。

## 未覆盖

- 真实用户试用、真实模型连接、真实运营商弱网和手机键盘展开仍未实测。
- 截图里的现场照片是生成的演示图，不是客户仓库；样例单据也是种子数据。
- 全页截图时为避免 sticky 顶栏在拼接图中重复，临时将 `.top` 设为 static；布局本身不受影响。

> **v0.1.3 证据边界**：以上为本地单机、种子数据、Playwright/Edge 模拟截图；不能当作真实客户、真机或真实弱网验收。真实用户 0，真实模型 0。

## v0.1.4 单位汇总补件

以下 5 张为 v0.1.4 同提交截图，由 `scripts/capture_units_v014.py` 在 `127.0.0.1:8781` 实跑生成；样例从 `/app/sample` 建立，逐行登记后签收，再从同一记录导出 CSV / Markdown。

| 文件 | 视口 | 页面 |
| --- | --- | --- |
| `assets/shots/dock-check-v0.1.4-workbench-1280.png` | 1280×900 | 今日收货；摘要和单位 chips 不再出现跨单位总数 |
| `assets/shots/dock-check-v0.1.4-receipt-1280.png` | 1280×900 | 收货台；5 行单位汇总表 + 8 行明细 |
| `assets/shots/dock-check-v0.1.4-signed-1280.png` | 1280×900 | 签收后；单位汇总仍在，行数据锁定 |
| `assets/shots/dock-check-v0.1.4-print-1280.png` | 1280×900 | 打印差异单；采购 / 送货 / 实收 / 破损 / 可用 / 差异均带单位，带签收人 |
| `assets/shots/dock-check-v0.1.4-receipt-390.png` | 390×844 | 手机收货台；单位汇总改为卡片，实收 / 破损 / 可用 / 差异首屏可见 |

### 已核对

- 单位汇总：包 2 行 30/30/30、瓶 2 行 20/18/16（破损 2）、箱 2 行 4/5/5、只 1 行 100/100/100、卷 1 行 3/3/3；共 5 个单位分组。
- 桌面 `doc=body=inner=1280`；手机 `doc=body=390`、`unitWrap=unitTable=312`，页面级无横向溢出，单位卡片 5 个、`data-label` 单元格 45 个。
- CSV 200，表头 `line_no,sku,name,unit,ordered,delivered,actual,damaged,usable,diff,status,note,photo`；8 行都有 `unit`，A-500 为 `箱`；SHA-256 `f7a3be859552f58d0c49f03f5a59d918a0b9e3ea3d44c615a1a5ae0f1f543bc3`。
- Markdown 200，SHA-256 `1db6e602c7974ef137126ae9bad13f99dbea12c4fde202186597c617154d536b`。
- 打印页存在 `2 箱`、`2 瓶`，签收人「收货员 罗之之」，签收备注「单位分组已核对，差异已拍照」。
- 证据索引：`assets/evidence/dock-check-v0.1.4-units.json`；差异单：`assets/evidence/dock-check-v0.1.4-diff.csv` / `.md`。

### 边界

- 仍是本地单机、种子数据和 Playwright/Edge 模拟；真实用户 0、真实模型 0。
- v0.1.3 的 12 张截图保留为历史基线，不冒充 v0.1.4 同提交截图。

## v0.1.5 设置与类型补件

以下 9 张为 v0.1.5 同提交截图，由 `scripts/capture_settings_v015.py` 在 `127.0.0.1:8782` 实跑生成；服务使用临时 SQLite 库，设置文件为仓库本机 `data/settings.json`，截图后未提交该文件。

| 文件 | 视口 | 页面 |
| --- | --- | --- |
| `assets/shots/dock-check-v0.1.5-settings-saved-1280.png` | 1280×900 | 本机设置保存成功；`?saved=1`、绿色提示、显示名「仓管 罗之之」、单位「箱」 |
| `assets/shots/dock-check-v0.1.5-settings-refreshed-1280.png` | 1280×900 | 去掉查询串后重开；提示消失，显示名与单位保留 |
| `assets/shots/dock-check-v0.1.5-settings-saved-390.png` | 390×844 | 手机设置保存成功；显示名「夜班收货 罗之之」、单位「箱」 |
| `assets/shots/dock-check-v0.1.5-settings-refreshed-390.png` | 390×844 | 手机去掉查询串后重开；提示消失，值保留 |
| `assets/shots/dock-check-v0.1.5-workbench-1280.png` | 1280×900 | 今日收货；5 个单位 chips，无跨单位总数 |
| `assets/shots/dock-check-v0.1.5-receipt-1280.png` | 1280×900 | 收货台；5 行单位表 + 8 行明细 |
| `assets/shots/dock-check-v0.1.5-signed-1280.png` | 1280×900 | 签收后；单位表仍在、行锁定、签收人可见 |
| `assets/shots/dock-check-v0.1.5-print-1280.png` | 1280×900 | 打印差异单；各数量带单位，页脚 v0.1.5 |
| `assets/shots/dock-check-v0.1.5-receipt-390.png` | 390×844 | 手机收货台；5 张单位卡片、45 个 `data-label` 单元格 |

### 已核对

- 桌面保存 POST 返回 **303** 到 `/app/settings?saved=1`；页面出现 `role=status` 的「设置已保存；刷新后仍会保留」，显示名「仓管 罗之之」、单位「箱」。
- 桌面去掉查询串重开：提示消失，显示名和单位仍保留；`inner=doc=body=1280`。
- 手机保存 POST 返回 **303** 到 `/app/settings?saved=1`；页面出现同一提示，显示名「夜班收货 罗之之」、单位「箱」。
- 手机去掉查询串重开：提示消失，值保留；`inner=doc=body=390`，无页面级横向溢出。
- 样例流程：5 个单位分组（包 30/30/30、瓶 20/18/16、箱 4/5/5、只 100/100/100、卷 3/3/3）；CSV 200、8 行、每行有 `unit`，SHA-256 `f7a3be859552f58d0c49f03f5a59d918a0b9e3ea3d44c615a1a5ae0f1f543bc3`；Markdown SHA-256 `1db6e602c7974ef137126ae9bad13f99dbea12c4fde202186597c617154d536b`。
- 签收页存在 `.signed-block`，签收人「收货员 罗之之」；打印页含 `2 箱`、`2 瓶` 和签收人。
- 证据索引：`assets/evidence/dock-check-v0.1.5-ui.json`；差异单：`assets/evidence/dock-check-v0.1.5-diff.csv` / `.md`。

### 边界

- 仍是本地单机、种子数据和 Playwright/Edge 模拟；真实用户 0、真实模型 0。
- 设置截图只验证显示名和默认单位的保存/刷新，没有保存真实模型 Key，也不调用第三方模型。
- v0.1.4 的 5 张单位截图与 v0.1.3 的 12 张基线截图保留为历史证据，不冒充 v0.1.5 同提交截图。

## 真实路由截图（D5）

- 截图不是离线模板渲染：同提交启动 uvicorn，SQLite 中创建真实暂停任务，Playwright 访问 `/app/review-tasks/{task_id}`。
- 宽度：1280 / 768 / 390 / 360；证据 JSON 同时记录取消 POST、恢复 POST 与完成态页面检查。
