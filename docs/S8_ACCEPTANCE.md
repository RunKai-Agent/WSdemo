# S8 单点核查验收记录

日期：2026-11-11。验收范围为本地 Demo、明确标注的合成材料与预留平台接口；不代表真实标书识别准确率，也不代表已经接入真实采购平台或可以自动认定串通。各类候选独立显示，最终由人工复核。

| 验收项 | 本次实际验证 |
|---|---|
| V01 | `test_same_handler_person_and_organization_are_independent`：同一合成人员及同一合成机构分别产生线索，双方证据可查；同源同块不同主体的线索键不会合并。 |
| V02 | 同名不同编号产生冲突、联系人不作为受托人；`test_purchaser_agent_context_is_not_bidder_authorization` 覆盖招标人代理语境。授权主体或事项不足时不形成同一受托人结论。 |
| V03 | `test_s8_platform.py` 覆盖批量原子性、重放、更正、项目/标段/来源登记、来源系统命名空间、内容指纹及跨案件拒绝；非合成写入需配置来源令牌，合成与真实平台记录不能导入同一项目。无接入显示 `not_connected`。生产用户身份与权限仍需平台接入。 |
| V04 | `test_three_management_roles_separately` 覆盖项目经理、技术负责人和安全员；`test_verified_members_to_screen_review_and_report` 覆盖原文绑定、确认、初筛及报告。 |
| V05 | 同名编号冲突、未确认 OCR、无校验位或校验位错误、类型/发证机关缺少支持均不能作为已确认编号一致；相关用例见 `test_s8_identity.py` 与 `test_s8_holdout.py`。 |
| V06 | `test_mixed_pdf_pages_and_reasonable_context`：两页分别载明其他投标人的营业执照持有人和授权书委托方；候选、页码和报告可追溯。另验证经原文确认且校验位正确的统一社会信用代码、标段隔离和重新绑定。 |
| V07 | `test_reasonable_context_and_ambiguous_names_are_not_mixed` 覆盖业绩、联合体、招标人、分包和模板；留出集另覆盖联合体。语境仍需人工核验。 |
| V08 | 缺主体/标段、同一名称归属不明及空白页面保持资料不足或部分覆盖；`test_unreadable_seal_or_empty_pages_are_not_cleared` 确认印章未核查提示。多页/附件边界不能可靠识别时不声称全覆盖。 |
| V09 | `test_s8_original_tamper_cannot_support_fresh_screen` 覆盖原件篡改、旧线索来源失效及禁止继续复核；平台证据哈希篡改与跨项目来源拒绝见 `test_s8_platform.py`。来源令牌不能证明上游事实本身真实。 |
| V10 | `test_correction_changes_revision_and_preserves_old_report` 覆盖追加更正、旧复核、初筛过期及旧 PDF 不变；规则指纹变化令受影响案件重新核查并保留历史。 |
| V11 | `test_scan_pdf_and_image_separate_authorization_sources` 使用合成照片和扫描 PDF 实际 OCR、分字段来源与人工校正；XLSX 相邻明确表头/单元格见 `test_xlsx_explicit_roles_preserve_cell_sources`。OCR 未确认保持待核验。 |
| V12 | `node frontend/verify-s8-ui.mjs` 在隔离浏览器绑定标段、确认主体代码、查看三类候选与平台并排来源、录入及更正人员、复核、刷新和生成 HTML；PDF 文本及复核决定在 `test_correction_changes_revision_and_preserves_old_report` 中读取核验。 |
| V13 | `node frontend/verify-s8-restart.mjs` 使用模拟模型在独立进程中断、重启和恢复并完成复核；`test_agent_s8_interrupt_resume_reuses_receipt` 验证幂等回执。模拟结果不算真实模型测试。 |
| V14 | `scripts/verify_s8_live_authorized.py` 对隔离合成平台成员与合成文件调用真实 Qwen，最终 `completed`；实际执行 `screen_management_members` 和该工具的独立复核。模型曾选择查看证据，领域路由在可核验候选存在时调整为对应工具，并非声称模型独立自主选择全部步骤。最终一次 7 次模型请求、输入 12,987 / 输出 1,113 tokens；脱敏执行记录在 `artifacts/acceptance/s8-live.json`。本轮所有 8 次真实案例尝试合计 39 次请求、输入 68,682 / 输出 5,703 tokens；其中早期等待补材或失败如实保留。 |
| V15 | `./scripts/verify.sh` 最新完整回归 311 次通过（含继承重复）；随后新增的空白/印章限制专项单独通过。`scripts.verify_s8_readonly_migration` 在用户数据库的只读备份上迁移两次，9 张既有表及原库哈希未变。前端 TypeScript 和构建通过；演示与留出集 SHA-256 核验通过。 |

留出集 `fixtures/holdout/s8/inputs.json` 是固定的合成结构化输入，不是未经参与者接触的真实业务文件。演示中的文本、表格、照片和 PDF 只覆盖明确标签和清晰内容：手写、模糊、复杂跨页表格、图片印章及未知附件边界不能保证识别。单次人员核查最多 200 条记录/候选，超限显示部分覆盖；不支持 DOCX。证件类型、发证机关及授权关系未由原文支持时不会当作已核验事实。所有主体身份、证据语境和结果需人工判断。
