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
