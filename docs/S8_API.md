# S8 预留接口（合成示例）

只导入调用方明确提供的数据，不采集账号或接入外部平台。先按 S1 接口在当前项目和来源系统登记同标段投标人。API 使用本地工作台已有访问边界；投产前须由接入系统实现认证、授权和审计。`synthetic` 必须明确，合成与真实平台记录不允许导入同一项目。此处不声称真实平台已接通。非合成记录的写入默认关闭；接入时通过 `BIAOZHENG_S8_PLATFORM_TOKENS` 配置来源系统到密钥的 JSON 映射，并在 `X-S8-Token` 请求头提供该来源密钥。工作台读取仍沿用现有本地访问边界，生产环境需进一步接入用户身份与权限控制。

`POST /api/cases/{case_id}/s8-platform-records` 接受最多100项 `records`，整个批次原子提交；来源系统与外部编号构成幂等键。示例将 `CASE_ID` 替换为当前项目，预先在 `demo-platform` 登记 `A`、`B`：

```json
{"records":[
 {"case_id":"CASE_ID","lot_id":"LOT-1","bidder_id":"A","source_system":"demo-platform","external_event_id":"demo-1","kind":"handler","handler_subject_id":"subject-1","handler_type":"person","action_type":"提交投标文件","occurred_at":"2026-01-01T08:00:00+08:00","source_ref":"合成事件 1","synthetic":true,"name":"合成人员","account_id":"shared-account","principal":"A","authorization_scope":"投标"},
 {"case_id":"CASE_ID","lot_id":"LOT-1","bidder_id":"B","source_system":"demo-platform","external_event_id":"demo-2","kind":"handler","handler_subject_id":"subject-1","handler_type":"person","action_type":"提交投标文件","occurred_at":"2026-01-01T08:05:00+08:00","source_ref":"合成事件 2","synthetic":true,"name":"合成人员","account_id":"shared-account","principal":"B","authorization_scope":"投标"}
]}
```

`kind=member` 使用 `external_record_id`、`person_subject_id`、`role` 和 `name`，必须包含同一组项目/标段/投标人/来源/时间；`kind=attachment` 使用 `external_document_id`、`document_type`、`file_sha256`、`uploaded_at`，文件哈希须属于该投标人在当前项目已上传的原件。纠正记录使用新的外部编号与 `supersedes_id`，原记录保留。`GET /api/cases/{case_id}/s8-platform-records?lot_id=LOT-1&bidder_id=A` 可分页查询脱敏资料；来源 ID 可通过案件证据接口读取，跨案件及内容指纹不符会被拒绝。

在同一来源中，主体标识相同和账号相同分别形成独立的候选线索。账号相同可能是因为共用账号。不同来源的同名主体不能视为同一稳定编号；没有授权主体和事项的办理记录不能推定共同受托。平台记录仍需人工核验真实性、授权范围和合理解释。没有平台记录时为资料不足，不显示已排除风险。

本地文件需先在调查工作台为已绑定投标人的材料标注标段；`POST /api/cases/{case_id}/s8-document-lots` 接受 `file_id`、`lot_id`，修改会产生新案件版本。人员记录接口是 `POST /api/cases/{case_id}/s8-records`；姓名、角色、证件和授权字段需分别绑定本案该投标人的原文，`field_sources` 可提供不同字段的证据 ID。图片/OCR 必须人工确认，校正须保留 OCR 原值和说明；原件不会覆盖。成员列表不返回证件号。缺字段、无标段、不确定页面归属均属于待核验。

对于已标注投标人材料，可从原文证据弹窗确认统一社会信用代码；接口 `POST /api/cases/{case_id}/confirmed-bidder-identifiers` 接受 `bidder_id`、`identifier`、`evidence_id`。代码必须通过格式及校验位检查、出现在该投标人的原文；同标段其他材料中明确的主体代码字段出现该代码时产生独立待复核线索。代码、名称和材料归属均需人工结合上下文确认。
