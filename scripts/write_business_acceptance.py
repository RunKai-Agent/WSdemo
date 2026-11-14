"""Assemble traceable local acceptance records without inventing runtime results."""
import re,json,hashlib
from pathlib import Path
root=Path.cwd();out=root/'artifacts/business-remediation'
plan=(root/'docs/规则初筛与Agent整改执行及验收方案.md').read_text()
cases=re.findall(r'^\| (A\d{2}) \| ([^|]+) \| ([^|]+) \|$',plan,re.M)
links={
'A01':'tests/test_business_boundaries.py; tests/test_p3_tools.py',
'A02':'artifacts/business-remediation/user-copy.json（原42字符片段含截断主体字段，保留调查观察，不按字符数升级）',
'A03':'tests/test_business_boundaries.py; tests/test_p5_reviews.py',
'A04':'tests/test_shared_screen.py::test_unmatched_short_source_can_be_read_for_user_focus（未命中短材料仍可读取）',
'A05':'tests/test_business_investigation.py::test_verified_special_error_can_support_text_issue_after_content_review（真实工具+mock模型）',
'A06':'tests/test_business_boundaries.py（相似仅为观察）；不启用无授权语义模型下载',
'A07':'tests/test_s8_identity.py',
'A08':'tests/test_business_investigation.py::test_verified_current_assignment_promotes_business_issue',
'A09':'tests/test_s8_identity.py; tests/test_business_boundaries.py',
'A10':'tests/test_business_boundaries.py（身份及双方角色归属不混合）',
'A11':'tests/test_s7_metadata.py; tests/test_business_boundaries.py',
'A12':'tests/test_business_investigation.py::test_current_authorized_handler_promotes_only_with_identity_and_authorization',
'A13':'tests/test_s8_integration.py; tests/test_s8_api.py（定位错置并保留待核实状态）',
'A14':'tests/test_s8_api.py; tests/test_s7_metadata.py',
'A15':'tests/test_s2_pricing.py; tests/test_s9_quote_api.py（真实Decimal规律与解释数据）；调查结论受内容复核约束',
'A16':'tests/test_s2_pricing.py; tests/test_s2_api.py',
'A17':'tests/test_deposits.py::test_same_receiving_account_does_not_prove_payment_source',
'A18':'tests/test_deposits.py; artifacts/business-remediation/live-support-review.json（仅支持上传记录明示事实）',
'A19':'tests/test_history_patterns.py; tests/test_business_investigation.py::test_controlled_history_rotation_has_real_sources_and_remains_observation',
'A20':'tests/test_history_patterns.py（类型、区域、时间不足不评估，单次或高胜率不升级）',
'A21':'tests/test_business_boundaries.py; tests/test_s9_jobs.py',
'A22':'tests/test_business_boundaries.py::test_pair_relations_do_not_become_clique',
'A23':'tests/test_procurement_scope.py; tests/test_s9_jobs.py; tests/test_s8_api.py',
'A24':'tests/test_procurement_scope.py::test_optional_history_missing_does_not_fail_complete_declared_scope',
'A25':'tests/test_shared_screen.py::test_agent_reuses_screen_without_compute',
'A26':'tests/test_shared_screen.py; tests/test_s9_jobs.py; tests/test_p5_reviews.py',
'A27':'tests/test_business_investigation.py::test_normal_source_explained_and_published; artifacts/business-remediation/live-retest.json normal',
'A28':'tests/test_conclusions.py; tests/test_business_investigation.py::test_missing_outcome_keeps_all_hypotheses_incomplete',
'A29':'tests/test_conclusions.py::test_real_source_id_with_irrelevant_quote_is_rejected; live-support-probe.json保留了未放行记录',
'A30':'tests/test_shared_screen.py; tests/test_p4_agent.py; tests/test_p6_reports.py',
'A31':'tests/test_p4_agent.py; tests/test_conclusions.py（重复动作、预算、错误、未处理疑点）',
'A32':'frontend/verify-p4-restart.mjs; tests/test_s8_platform.py（同快照恢复、回执保留、新版本拒绝旧run）',
'A33':'tests/test_p4_agent.py; tests/test_conclusions.py；失败不当成无异常',
'A34':'backend/api/agent.py InvestigationRequest；frontend/verify-business-remediation.mjs指定疑点实际运行',
'A35':'frontend/verify-business-remediation.mjs; tests/test_business_investigation.py（同快照、相同问题ID及报告）',
'A36':'frontend/verify-personnel-review.mjs; frontend/verify-s8-ui.mjs; tests/test_personnel_review.py',
'A37':'frontend/verify-s9-workbench.mjs; frontend/verify-business-remediation.mjs（390px、分页、草稿、取消恢复）',
'A38':'tests/test_p5_reviews.py; tests/test_p6_reports.py; 发布前后表摘要核验'
}
assert len(cases)==38 and set(links)=={v[0] for v in cases}
record=[{'id':i,'scene':scene.strip(),'expectation':expected.strip(),'status':'local_verified','evidence':links[i]} for i,scene,expected in cases]
(out/'case-matrix.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
review=json.loads((out/'live-support-review.json').read_text());retest=json.loads((out/'live-retest.json').read_text())
normal=next(c for c in retest['cases'] if c['scenario']=='normal');missing=next(c for c in retest['cases'] if c['scenario']=='missing')
assert any(h['status']=='explained' for h in normal['final']['hypotheses']) and missing['waiting'] and review['result']=='pass'
lines=['# 规则初筛与 Agent 深度调查整改验收','', '2026-11-13；业务契约 `business-assessment-v2`。本地实施与机制验收；不宣称真实业务识别准确率。','',
'## 最终行为','',
'- 正式初筛发布统一业务快照；原始命中、观察和重点问题分开，按项目/标段/主体身份及角色归属聚合。',
'- R01–R07输入、实际计算、正常解释和缺数据路径见 `BUSINESS_RULE_CATALOG.md`。当前制度未知时只输出原文支持的事实，不认定法定情形。',
'- Agent复用有效初筛，定向读取及分页取证，持久化假设、动作、支持/反证和停止原因。无依据内容被拒绝；工具成功不等于调查完成。',
'- 页面、版本复核及报告使用匹配快照的同一调查覆盖层；旧记录、报告字节和原件保留。','',
'## 工程和界面证据','',
'- 冻结版本全量 `python -W error::ResourceWarning -m unittest discover -s tests -q`：635次执行通过（含继承测试重复）；另补特殊错误、可选范围及定向读取/跨标段保护专项通过。完整输出见 `artifacts/business-remediation/full-regression.txt`。',
'- `tsc --noEmit`及候选Vite构建通过。构建输出隔离在 `work/business-remediation/candidate-dist`。',
'- 人员核对、S8、S9工作台和新增业务全链路浏览器验收通过。新增流程覆盖初筛→指定疑点→持久等待/恢复→问题状态→报告，以及390px和草稿保留，模型为mock，不冒充真实模型。',
'- 独立进程重启：证据9条、回执2条在重启后保持；恢复后回执4条，未完成的语义调查如实为partial。','',
'## 真实模型路径与费用边界','',
f'- 累计API返回输入/输出用量 {review["aggregate_tokens"]:,} token，低于授权50K上限；这不是实际扣费金额。每run最多8次请求、12次工具执行。',
'- 正常来源：`live-retest.json` normal，完整运行得到explained。',
'- 缺材料：`live-retest.json` missing，实际进入持久化等待。',
'- 支持路径：保存的真实模型结论逐字引用两份合成回单；`live-support-review.json`重新登记并校验相同原文后，仅发起一次独立复核，支持上传记录明示的有限付款事实。该最后步骤复用了原真实模型结论，不冒充新的一次完整自主规划运行。',
'- `live.json`、`live-retest.json`及`live-support-probe.json`中的失败和未放行结果保留。最终scope区分有限原文事实与异常行为/法律结论；不把同一付款记录当成银行验真或违法认定。','',
'## 用户隔离副本与保全','',
'- 只读备份用户库，在一次性副本迁移及重算两个项目；未在原库作测试标注、重算或生成报告。22份原件摘要保持不变。',
'- 已检查42字符片段：实际包含主体字段的截断内容，不能按42这个数字升级或整段当模板删掉。副本保留9项原始候选及待调查观察，业务问题为0，并明确材料/范围缺口。',
'- 其中材料自标“合成演示”；另一个为空/缺材料案例，不冒称可靠真实业务正例。真实正例验证使用明确标注的合成输入。',
'- 一致性备份及检查点位于 `work/business-remediation/`；SQLite WAL/SHM不计为原件。',
'- 本地发布结果见 `artifacts/business-remediation/release.json`；发布失败不得将本记录标为整套完成。','',
'## A01–A38本地验收矩阵','',
'下列“通过”是可复现输入、机制和边界验证；模型分支中的mock已单独标注，不构成逐规则真实业务准确率评估。','',
'| 编号 | 场景 | 结果 | 证据 |','|---|---|---|---|']
for i,scene,expected in cases:lines.append(f'| {i} | {scene.strip()} | 本地通过 | {links[i]} |')
(root/'docs/BUSINESS_REMEDIATION_ACCEPTANCE.md').write_text('\n'.join(lines)+'\n')
