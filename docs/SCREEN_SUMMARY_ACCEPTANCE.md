# 初筛结果整改验收（2026-11-14）

执行状态与结果状态分开：已发布初筛显示“规则初筛已完成”，缺口、线索、问题分别计数；排队、运行、取消或中断依据实际任务状态。删除顶部重复提醒、待确认制度/方式行、逐工具重复的范围说明及通用免责声明。具体缺口按原因合并、材料去重，保留标注、材料和人员核对入口；算法样本门槛不伪装成材料问题。

主摘要直接展示有来源支持的事实，同名未核验等具体线索独立显示。原始核查卡片、原文、筛选、分页及技术细节保留，页面与新报告采用同一摘要投影。

修复实际漏判：双方已确认且校验有效的居民身份证按编号比较，不要求发证机关相同或非空；机构不能用个人身份证确认为同一主体。其他证件条件保留。新人工记录明确确认本次投标岗位时，可作为当前任职依据；历史业绩、过往项目、曾任仍排除，不将旧记录自动升级为已确认。

## 兼容与保全

`screen-summary-v1` 为非持久化展示投影，旧业务快照读取时生成，旧快照、人工复核及已保存报告不回写。`assessment.status` 保留旧覆盖语义，新增 `execution_state`、`coverage_state`；主界面不再用覆盖不完整推断执行未完成。身份规则升级沿用已有迁移使旧结果过期，保留上次完成结果及重新初筛入口。

## 证据

- `work/screen-summary/summary-final.log`：34 次专项执行通过，含实际 API、报告、缺口去重、身份及本次任职。
- `artifacts/screen-summary/browser.json`：四类完成结果、执行中/中断区别、标注入口和 390px 布局。
- `artifacts/screen-summary/flow/browser.json`：合成回单问题、Agent 等待/继续、页面/报告一致（mock 模型）。
- `artifacts/screen-summary/personnel/browser.json`：条件字段、跨材料来源、重跑、报告和窄屏。
- 最终全量回归：`work/screen-summary/regression-final.log`；候选构建：`work/screen-summary/candidate-dist`。
- 正式服务升级保全：`artifacts/screen-summary/release.json`；只读页面检查：`artifacts/screen-summary/live-smoke.json`。

本次无付费模型调用。验证范围为工程行为及隔离合成案例，不据此声称真实业务识别准确率。

最终结果：全量 662 次执行通过（120.667 秒，含继承重复）；TypeScript、生产构建、编译及 diff 检查通过。本地 8765 升级与只读页面验收通过，22 份原件和检查点未变，仅身份规则指纹表按预期更新。
