# S1 业务记录接口（合成示例）

全部为线索，不是违法认定。默认历史适配器未连接；`SyntheticHistory` 只用于本地测试，禁止冒充真实历史。历史查询支持 participation、quote、presentation 类型并在调用方给定稳定主体与时间覆盖时查询。HTTP 接口与 OpenAPI: `/docs`；以下以 `http://127.0.0.1:8765` 为例。先创建项目，使用返回的 ID 替换 CASE。所有例子为合成数据。

```sh
curl -s -X POST http://127.0.0.1:8765/api/cases -H 'Content-Type: application/json' -d '{"name":"合成项目"}'
export CASE='替换成返回的ID'
curl -s -X POST "http://127.0.0.1:8765/api/cases/$CASE/business-bidders" -H 'Content-Type: application/json' -d '{"lot_id":"L1","bidder_id":"A","source_system":"demo"}'
curl -s -X POST "http://127.0.0.1:8765/api/cases/$CASE/business-coverage" -H 'Content-Type: application/json' -d '{"lot_id":"L1","bidder_id":"A","source_system":"demo","kind":"documents","start":"2025-01-01T00:00:00Z","end":"2027-01-01T00:00:00Z","source_ref":"demo:coverage"}'
curl -s -X POST "http://127.0.0.1:8765/api/cases/$CASE/business-events" -H 'Content-Type: application/json' -d "{\"source_system\":\"demo\",\"external_event_id\":\"req-1\",\"case_id\":\"$CASE\",\"lot_id\":\"L1\",\"bidder_id\":\"A\",\"event_type\":\"document_required\",\"occurred_at\":\"2026-01-01T00:00:00Z\",\"payload\":{\"requirement_id\":\"R1\",\"document_type\":\"证明\",\"deadline\":\"2026-01-03T00:00:00Z\"},\"source_ref\":\"demo:req-1\"}"
curl -s -X POST "http://127.0.0.1:8765/api/cases/$CASE/business-events" -H 'Content-Type: application/json' -d "{\"source_system\":\"demo\",\"external_event_id\":\"rem-1\",\"case_id\":\"$CASE\",\"lot_id\":\"L1\",\"bidder_id\":\"A\",\"event_type\":\"document_reminded\",\"occurred_at\":\"2026-01-02T00:00:00Z\",\"payload\":{\"requirement_id\":\"R1\"},\"source_ref\":\"demo:rem-1\"}"
curl -sG "http://127.0.0.1:8765/api/cases/$CASE/participation-summary" --data-urlencode 'bidder_id=A' --data-urlencode 'lot_id=L1' --data-urlencode 'start=2025-01-01T00:00:00Z' --data-urlencode 'end=2026-01-10T00:00:00Z' --data-urlencode 'at=2026-01-10T00:00:00Z'
```

预期 `missing_documents.requirements[0]` 的 `overdue` 与 `currently_missing` 均为 true；高价、共同参投和无覆盖的答辩次数均为 `needs_input`。记录覆盖由来源声明，不代表系统已经接入真实平台；查询对象必须事先绑定项目、标段和来源。`source_ref` 是外部业务记录定位，不是材料证据 ID。

控制价：POST `business-controls`，字段 `lot_id,amount,currency,tax_basis,price_basis,source_ref`。报价事件 payload 必须明确 `amount,currency,tax_basis,price_basis`；作为其他投标人的比较基准还须 `bid_status=valid`。高价阈值环境变量 `BIAOZHENG_HIGH_QUOTE_THRESHOLD` 默认为0.10，仅演示假设。投标人的当前报价取评估时刻之前最后一条有效事件；报价历史只列实际事件。

缺件事件：`document_required` 需 requirement_id、document_type、deadline；`document_reminded` 和 `document_submitted` 需 requirement_id；`document_deadline_changed` 需 requirement_id、deadline；`document_requirement_cancelled` 需 requirement_id。答辩事件需 session_id。修正用 supersedes_event_id，保留原事件；不可跨项目、主体、标段、事件类型更正。

分析输出包含 `event_revision`；本阶段业务结果为即时查询，尚未写入现有 LangGraph 调查快照、复核和报告，这些接入属于 S5。已覆盖区间是调用方的声明，系统无法核实声明本身是否完整。

合成共同参投：先在同标段登记 A、B，再请求 `participation-summary` 并传 `other_bidder_id=B&history_mode=synthetic`；仅支持演示主体 A/B，返回标注“合成演示数据”的固定项目。默认不传此参数即未接入。
