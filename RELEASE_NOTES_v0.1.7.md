# Dock Check v0.1.7

这是 v0.1.6 AI 复核的边界修复版，不移动 v0.1.6 的 tag 或 Release。

## 修复

- **待登记不再当短少**：`actual` 缺失、`counted=false` 的行保持「待登记」。`line_context` 返回 `pending=true`、`calculated.confirmed=false`、短少 0；`claim_basis` 把待登记行放入 `pending_lines`，只汇总已盘点行。
- **生成物保留待核实**：判断、解释和索赔草稿都会提示「X 行待登记，尚未盘点，未计入本次短少」；草稿末尾追加标准待核实句，避免把未知数量写成已确认索赔。
- **旧页面保存不再 500**：两个客户端读取同一 review revision，先保存的一方成功；旧页面再提交返回 409，数据库保留首版，页面回填本次编辑内容，用户可在当前 revision 直接再次保存。
- **规划分支有证据**：同一个决策器读取 `discrepancy_lines` 的真实 `count`：`>0` 继续 `claim_basis`，`=0` 直接 `finish`；两条轨迹保存在 `assets/evidence/dock-check-v0.1.7-plan-branches.json`。

## 验证

- 本地 `pytest`：31/31 通过。
- 新增测试覆盖：待登记行、明确 `actual=0` 的缺货行、正常部分短少、旧 revision 保存 409、同一决策器读取真实工具结果后分支。
- UI 证据：待登记复核 1280、旧页面保存 409 1280、冲突恢复 1280、待登记复核 390；1280/390 页面级 `scrollWidth` 等于视口。
- 模型仍为本地 OpenAI 兼容 mock；不是真实语言模型、真实 Key 或真实供应商单据。

## 边界

- 真实模型质量、费用和用户试用未验证。
- Firefox/Safari、弱网、旧安卓、实体手机键盘未覆盖。
- 本仓 workflow 只有 `test` job，没有 Docker/GHCR job；本机未运行 Docker。
