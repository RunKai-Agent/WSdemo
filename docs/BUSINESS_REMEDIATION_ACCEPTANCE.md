# 规则初筛与 Agent 深度调查整改验收

状态：本次工程整改、验收及本地升级完成。

2026-11-13；业务契约 `business-assessment-v2`。本地实施与机制验收；不宣称真实业务识别准确率。

## 最终行为

- 正式初筛发布统一业务快照；原始命中、观察和重点问题分开，按项目/标段/主体身份及角色归属聚合。
- R01–R07输入、实际计算、正常解释和缺数据路径见 `BUSINESS_RULE_CATALOG.md`。当前制度未知时只输出原文支持的事实，不认定法定情形。
- Agent复用有效初筛，定向读取及分页取证，持久化假设、动作、支持/反证和停止原因。无依据内容被拒绝；工具成功不等于调查完成。
- 页面、版本复核及报告使用匹配快照的同一调查覆盖层；旧记录、报告字节和原件保留。

## 工程和界面证据

- 冻结版本全量 `python -W error::ResourceWarning -m unittest discover -s tests -q`：635次执行通过（含继承测试重复）；另补特殊错误、可选范围及定向读取/跨标段保护专项通过。完整输出见 `artifacts/business-remediation/full-regression.txt`。
- `tsc --noEmit`及候选Vite构建通过。构建输出隔离在 `work/business-remediation/candidate-dist`。
- 人员核对、S8、S9工作台和新增业务全链路浏览器验收通过。新增流程覆盖初筛→指定疑点→持久等待/恢复→问题状态→报告，以及390px和草稿保留，模型为mock，不冒充真实模型。
- 独立进程重启：证据9条、回执2条在重启后保持；恢复后回执4条，未完成的语义调查如实为partial。

## 真实模型路径与费用边界

- 累计API返回输入/输出用量 45,553 token，低于授权50K上限；这不是实际扣费金额。每run最多8次请求、12次工具执行。
- 正常来源：`live-retest.json` normal，完整运行得到explained。
- 缺材料：`live-retest.json` missing，实际进入持久化等待。
- 支持路径：保存的真实模型结论逐字引用两份合成回单；`live-support-review.json`重新登记并校验相同原文后，仅发起一次独立复核，支持上传记录明示的有限付款事实。该最后步骤复用了原真实模型结论，不冒充新的一次完整自主规划运行。
- `live.json`、`live-retest.json`及`live-support-probe.json`中的失败和未放行结果保留。最终scope区分有限原文事实与异常行为/法律结论；不把同一付款记录当成银行验真或违法认定。

## 用户隔离副本与保全

- 只读备份用户库，在一次性副本迁移及重算两个项目；未在原库作测试标注、重算或生成报告。22份原件摘要保持不变。
- 已检查42字符片段：实际包含主体字段的截断内容，不能按42这个数字升级或整段当模板删掉。副本保留9项原始候选及待调查观察，业务问题为0，并明确材料/范围缺口。
- 其中材料自标“合成演示”；另一个为空/缺材料案例，不冒称可靠真实业务正例。真实正例验证使用明确标注的合成输入。
- 一致性备份及检查点位于 `work/business-remediation/`；SQLite WAL/SHM不计为原件。
- 本地发布结果见 `artifacts/business-remediation/release.json`；发布失败不得将本记录标为整套完成。

## A01–A38本地验收矩阵

下列“通过”是可复现输入、机制和边界验证；模型分支中的mock已单独标注，不构成逐规则真实业务准确率评估。

| 编号 | 场景 | 结果 | 证据 |
|---|---|---|---|
| A01 | 相同标题、项目名、通用承诺 | 本地通过 | tests/test_business_boundaries.py; tests/test_p3_tools.py |
| A02 | 截图所示“重复字符42”类型 | 本地通过 | artifacts/business-remediation/user-copy.json（原42字符片段含截断主体字段，保留调查观察，不按字符数升级） |
| A03 | 相同指定模板/技术规范 | 本地通过 | tests/test_business_boundaries.py; tests/test_p5_reviews.py |
| A04 | 不能找到公共来源的短段落 | 本地通过 | tests/test_shared_screen.py::test_unmatched_short_source_can_be_read_for_user_focus（未命中短材料仍可读取） |
| A05 | 自主方案相同且包含经项目资料核实的特殊错误 | 本地通过 | tests/test_business_investigation.py::test_verified_special_error_can_support_text_issue_after_content_review（真实工具+mock模型） |
| A06 | 仅语义改写相似 | 本地通过 | tests/test_business_boundaries.py（相似仅为观察）；不启用无授权语义模型下载 |
| A07 | 只有姓名相同/姓名相同但证件冲突 | 本地通过 | tests/test_s8_identity.py |
| A08 | 身份、岗位和本次投标归属均核实一致 | 本地通过 | tests/test_business_investigation.py::test_verified_current_assignment_promotes_business_issue |
| A09 | 不同标段的同一人 | 本地通过 | tests/test_s8_identity.py; tests/test_business_boundaries.py |
| A10 | 同名不同人、不同岗位的多组人员关系 | 本地通过 | tests/test_business_boundaries.py（身份及双方角色归属不混合） |
| A11 | 同作者/软件/IP/账号 | 本地通过 | tests/test_s7_metadata.py; tests/test_business_boundaries.py |
| A12 | 有效授权和行为记录支持同一办理主体 | 本地通过 | tests/test_business_investigation.py::test_current_authorized_handler_promotes_only_with_identity_and_authorization |
| A13 | 本次签署/关键主体字段出现另一投标人信息 | 本地通过 | tests/test_s8_integration.py; tests/test_s8_api.py（定位错置并保留待核实状态） |
| A14 | 联合体、业绩、制造商、招标人或合法分包引用 | 本地通过 | tests/test_s8_api.py; tests/test_s7_metadata.py |
| A15 | 自主报价中存在经核实的异常规律 | 本地通过 | tests/test_s2_pricing.py; tests/test_s9_quote_api.py（真实Decimal规律与解释数据）；调查结论受内容复核约束 |
| A16 | 定额、费率、限价、舍入或口径不同造成报价相似 | 本地通过 | tests/test_s2_pricing.py; tests/test_s2_api.py |
| A17 | 相同保证金收款账号/同一保函机构 | 本地通过 | tests/test_deposits.py::test_same_receiving_account_does_not_prove_payment_source |
| A18 | 可核实的同一付款账户记录 | 本地通过 | tests/test_deposits.py; artifacts/business-remediation/live-support-review.json（仅支持上传记录明示事实） |
| A19 | 可靠历史数据中的轮流中标/固定陪标等模式 | 本地通过 | tests/test_history_patterns.py; tests/test_business_investigation.py::test_controlled_history_rotation_has_real_sources_and_remains_observation |
| A20 | 历史覆盖不足/地区业务差异/单次退出 | 本地通过 | tests/test_history_patterns.py（类型、区域、时间不足不评估，单次或高胜率不升级） |
| A21 | 同一问题出现在多附件、多位置 | 本地通过 | tests/test_business_boundaries.py; tests/test_s9_jobs.py |
| A22 | A–B和B–C分别有关系 | 本地通过 | tests/test_business_boundaries.py::test_pair_relations_do_not_become_clique |
| A23 | 重要材料缺失、解析失败、范围未知 | 本地通过 | tests/test_procurement_scope.py; tests/test_s9_jobs.py; tests/test_s8_api.py |
| A24 | 当前任务不适用的可选外部记录未提供 | 本地通过 | tests/test_procurement_scope.py::test_optional_history_missing_does_not_fail_complete_declared_scope |
| A25 | Agent进入已有同版本初筛 | 本地通过 | tests/test_shared_screen.py::test_agent_reuses_screen_without_compute |
| A26 | 材料、标注、解析、参数或规则改变 | 本地通过 | tests/test_shared_screen.py; tests/test_s9_jobs.py; tests/test_p5_reviews.py |
| A27 | Agent发现模板足以解释疑点 | 本地通过 | tests/test_business_investigation.py::test_normal_source_explained_and_published; artifacts/business-remediation/live-retest.json normal |
| A28 | 反证工具成功但没有回答当前正常解释 | 本地通过 | tests/test_conclusions.py; tests/test_business_investigation.py::test_missing_outcome_keeps_all_hypotheses_incomplete |
| A29 | 引用真实ID但内容与结论无关，或主体/岗位/金额不符 | 本地通过 | tests/test_conclusions.py::test_real_source_id_with_irrelevant_quote_is_rejected; live-support-probe.json保留了未放行记录 |
| A30 | 来源ID伪造、跨项目、原件篡改 | 本地通过 | tests/test_shared_screen.py; tests/test_p4_agent.py; tests/test_p6_reports.py |
| A31 | 重复动作无新信息、超预算、连续工具错误 | 本地通过 | tests/test_p4_agent.py; tests/test_conclusions.py（重复动作、预算、错误、未处理疑点） |
| A32 | 暂停、重启、同快照恢复及补材料 | 本地通过 | frontend/verify-p4-restart.mjs; tests/test_s8_platform.py（同快照恢复、回执保留、新版本拒绝旧run） |
| A33 | 模型结构化输出非法、服务失败 | 本地通过 | tests/test_p4_agent.py; tests/test_conclusions.py；失败不当成无异常 |
| A34 | 默认列表未升级的观察被用户指定调查 | 本地通过 | backend/api/agent.py InvestigationRequest；frontend/verify-business-remediation.mjs指定疑点实际运行 |
| A35 | 页面、问题复核、Agent和导出报告 | 本地通过 | frontend/verify-business-remediation.mjs; tests/test_business_investigation.py（同快照、相同问题ID及报告） |
| A36 | 人员核对保存、追加更正与重新初筛 | 本地通过 | frontend/verify-personnel-review.mjs; frontend/verify-s8-ui.mjs; tests/test_personnel_review.py |
| A37 | 多问题分页、390px窄屏、取消/恢复 | 本地通过 | frontend/verify-s9-workbench.mjs; frontend/verify-business-remediation.mjs（390px、分页、草稿、取消恢复） |
| A38 | 旧契约、旧人工复核和旧报告 | 本地通过 | tests/test_p5_reviews.py; tests/test_p6_reports.py; 发布前后表摘要核验 |

## 本地发布验收

- 当前服务 `http://127.0.0.1:8765`，后端业务契约 `business-assessment-v2`，计算契约 `s9-result-v4`；静态资源 SHA-256 与隔离候选构建一致。
- 发布前无活动任务，一致性备份完成。22份原件和检查点未变；原有表仅 `s8_rule_state` 规则指纹发生预期变化，新增 `investigation_assessments` 表。没有覆盖恢复用户数据库。
- 发布后只读浏览器检查通过；原有人工复核、版本、报告及材料表摘要再次核对不变。旧快照明确显示历史业务语义，须按需要重新规则初筛，不改写历史结论。
- 最后增加的定向短材料读取与跨标段保护专项140次执行通过；完整回归635次及特殊错误、可选范围专项证据分别保存，不虚称全部用例均为独立案例。
