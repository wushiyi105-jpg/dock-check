# Dock Check · AI 能力方案（v1.4）

## 0. v0.1.7 修复记录

- `counted=false` 或状态「待登记」的行不再参与短少计算：`line_context` 返回 `pending=true`、`calculated.confirmed=false`、`calculated.short=0`；`claim_basis` 把它们放入 `pending_lines`，只汇总已盘点行。
- 判断、解释、索赔草稿都保留「待登记/待核实」提示；草稿末尾追加「尚未盘点，未计入本次短少」。
- 旧页面保存草稿不再抛 500：`POST /app/reviews/{id}/claim` 捕获 `RevisionConflict`，返回 409，首版留在数据库，本次编辑回填到当前 revision 的页面，用户可直接再次保存。
- 新增测试覆盖：缺失实收的待登记行、明确 `actual=0` 的缺货行、正常部分短少、两客户端旧 revision 保存 409、同一决策器读取真实工具结果后分支；当前 31 条。
- 分支证据 `assets/evidence/dock-check-v0.1.7-plan-branches.json` 保存同一决策逻辑在 `discrepancy_lines.count>0` 与 `=0` 两条轨迹，证明第二轮模型输入包含上一轮真实工具结果。

## 1. 目标任务

一张到货差异单在签收前后，收货员要快速回答三件事：这张单的风险有多高、为什么、接下来怎么向供应商说明。Dock Check 的 AI 复核把这三件事串成一条任务：

1. 模型读取单据摘要和按单位汇总，决定先查异常行还是查索赔依据；
2. 应用层执行已登记的业务工具，把真实计算结果作为观察放回对话；
3. 模型给出风险判断和带来源的解释；
4. 模型生成可编辑、可保存、可导出的差异/索赔草稿。

入口：`/app/receipts/{id}` → 「AI 复核差异」→ `/app/receipts/{id}/review`。模型未配置、用户未勾选发送范围或请求失败时，页面保留原单并给回收货台/重试入口。

## 2. 四项能力

| 能力 | 输入 | 输出与页面位置 | 实现 |
| --- | --- | --- | --- |
| 判断 | 单据摘要、异常计数、按单位汇总、工具轨迹 | `judgment.severity`、`categories`、`rationale`、`citations`、`uncertainties`；复核页「判断」卡片 | `app/review.py:run_review` → `judge_receipt`；提示词 `prompts/dock-check_judge.md` |
| 解释 | 上下文、工具轨迹、判断 | `explanation.summary`、`points`、`citations`、`uncertainty`；复核页「解释」卡片 | `explain_receipt`；提示词 `prompts/dock-check_explain.md` |
| 生成 | 上下文、工具轨迹、判断、解释 | `claim.title`、`claim.body`、`citations`；复核页可编辑 textarea，保存到 `receipt-review` 记录，可导出 Markdown | `generate_claim`；提示词 `prompts/dock-check_generate.md` |
| 规划 | 目标、当前工具历史、每个工具的真实返回 | `tool_trace`：步骤、工具、参数、返回摘要、错误、停止原因；复核页「工具轨迹」 | `run_review` 循环 + `execute_tool`；提示词 `prompts/dock-check_plan.md` |

字段提取仍是辅助能力：`/app/assistant` 的 `generate_draft()` 只提出字段候选，标「待确认」，不进入本复核的正式结论。

## 3. 业务工具

工具注册在 `dock_check/app/review.py:ALLOWED_TOOLS`，只接受以下动作：

| 工具 | 参数 | 返回 | 计算来源 |
| --- | --- | --- | --- |
| `receipt_context` | 无 | 摘要、状态计数、待登记行数、按单位汇总、revision | `domain/receipts._refresh` 已算好的 `summary`/`unit_totals`/`counts` |
| `discrepancy_lines` | `statuses` 可选数组 | 异常行列表、数量 | `result["lines"]` 的状态 |
| `line_context` | `line_no` 整数 | 单行数量、差异、短少/多送/未订购/破损；待登记行返回未知、不计短少 | 应用层按采购、可用、实收计算 |
| `claim_basis` | 无 | 按单位汇总**已盘点行**的短少、破损、未订购、多送；`pending_lines` 单独列出且不计入 | 应用层计算，不调用模型 |
| `finish` | 无 | 结束规划 | 模型选择 |

工具不接受 SQL、文件路径、URL、任意代码或未登记动作；行号越界、状态值不在白名单、参数不是对象都会返回 `ReviewError` 并被记录为失败步骤。

## 4. 规划反馈与失败处理

`run_review()` 先执行一次 `receipt_context`，把真实返回放入 `history[0]`。之后每一轮把 `context + history` 交给模型，模型只返回一个 `action/args/reason`；应用层校验动作、执行工具、把结果追加到历史，再进入下一轮。最多 5 个工具步骤。

- 有异常时：模型可以选 `discrepancy_lines` → 读取异常行 → 再选 `claim_basis` → 读取按单位索赔依据 → `finish`。
- 没有异常时：模型可以在读取 `discrepancy_lines` 的真实 `count=0` 后 `finish`，轨迹只有摘要、异常行和结束三步。
- v0.1.7 的分支证据用同一个决策器跑「4 行异常」和「0 行异常」两张单，第二轮模型输入分别包含上一轮的 `count=4` / `count=0`，下一动作分别为 `claim_basis` / `finish`。
- 工具失败：错误写入 `tool_trace`，循环继续，模型可改用有效参数或结束；页面显示「失败」步骤，不把错误结果当成事实。
- 重复调用同一工具同一参数：停止并记录 `duplicate_action`。
- 达到步数上限：停止并记录 `max_steps`，仍继续生成判断和草稿。

这些分支在 `tests/test_ai_review.py` 用脚本化模型覆盖，不调用第三方模型。

## 5. 来源与校验

模型返回的 `citations[].source` 只允许：

- `summary`
- `line:<行号>.<字段>`，字段限 ordered/delivered/actual/counted/damaged/usable/diff/status/note
- `unit:<单位>.<字段>`，字段限 lines/pending/ordered/delivered/actual/damaged/usable/diff
- `tool:<步号>`

应用层用 `_resolve_source()` 在上下文或工具历史中解析 source，并把展示的标签和值替换成实际计算值；解析不到的 source 从 citations 删除，写入 `uncertainties` 的「来源未定位」。模型不能凭一段文字伪造数量依据。

## 6. 用户确认与数据范围

复核页在请求模型前显示发送范围：

- 默认发送：单据摘要、SKU、品名、单位、采购/送货/实收/破损/可用/差异/状态。
- 可选：本单行备注（复选框，默认不勾选）。
- 不发送：照片、签收人、模型 Key、原始表单、联系方式。

必须勾选「我已核对发送范围」才能 POST；未勾选时服务端 400，且不会构造模型客户端。模型设置仍由 `/app/settings/ai` 管理，Key 以 Fernet 密文本机保存，页面只显示末四位。

## 7. 生成物与正式记录

`claim` 只写入 `receipt-review` 私有草稿记录，不修改收货单的 `revision`、行数据或签收状态。用户可在复核页编辑正文后保存；保存用 `expected_revision` 校验。旧页面提交时返回 409，首版不被覆盖，本次编辑回填到当前 revision 的页面，用户可直接再次保存。

- 查看：`GET /app/reviews/{id}`
- 保存草稿：`POST /app/reviews/{id}/claim`
- 导出：`GET /app/reviews/{id}.md`
- 原单不变：`/app/receipts/{id}` 的 CSV/Markdown/打印仍走原业务导出。

## 8. 模型接入与 CI

- 端口：`dock_check/ports/model_client.py` 的 `ModelClient` 声明 `judge_receipt`、`explain_receipt`、`generate_claim`、`plan_receipt`。
- 适配器：`dock_check/adapters/model_api.py` 的 `OpenAICompatibleClient`，OpenAI 兼容 `/chat/completions`，`temperature=0`。
- 提示词：`prompts/dock-check_judge.md`、`_explain.md`、`_generate.md`、`_plan.md`。
- CI 使用 `tests/test_ai_review.py` 的固定模型响应，验证设置、发送确认、工具轨迹、来源解析、待登记行、草稿冲突恢复、工具结果分支、导出和工具失败分支；不请求第三方，不使用真实 Key。
- 真实模型效果待用户配置自己的 Key 后验证；模拟通过只证明协议、工具边界和业务集成。

## 9. 未验证项

- 真实供应商单据、真实模型输出质量和多轮对话成本未验证。
- 弱网、Safari/Firefox、旧安卓、实体手机键盘未覆盖。
- 本机未运行 Docker；容器探活只在 GitHub Actions。
- 真实用户试用人数仍为 0。

## 任务生命周期（v0.1.8）

- 复核任务存 `review_tasks` 表；每次模型或工具调用成功即写检查点，中断后从第一个未完成调用继续，已完成步骤不重复执行。
- 状态：running → paused / cancelled / stale / config_changed / done；取消后不再发起模型调用。
- 同一幂等键只创建一个任务；并发推进用 version 条件更新，只有一个写入者成功。
- 预算：单任务最多 8 次成功模型调用、15 分钟；失败重试不重复扣预算。
- 确认页与任务页显示本次请求目的地主机和模型名；目的地、模型或 Key 指纹变化需重新确认。

## 第三轮整改（D1–D5）

- **D1 恢复按钮**：暂停/失败任务页表单提交 `/resume`；`/advance` 在暂停态先执行状态转换，再进入驱动。
- **D2 租约互斥**：模型调用前用 `json_extract` 条件写 + owner token 抢占；未到期租约拒绝第二个执行者，过期才可接管。
- **D3 配置指纹**：`/reconfirm` 校验页面 hidden 指纹，页面同时展示旧/新目的地与模型；配置变化后旧页面返回 409。
- **D4 稳定结果 ID**：复核结果 ID 由 `task_id` 决定；column-map 完成态补引用且保存幂等。
- **D5 真实路由证据**：任务页截图由同提交 uvicorn + SQLite 持久化任务 + Playwright 实际 HTTP 访问生成，记录 URL、任务 ID 与动作状态。
