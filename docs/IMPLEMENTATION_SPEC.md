# 标证：成熟 Demo 实施规格（交给 GPT-6.1 Terra）

版本：1.0；日期：2026-11-09。
项目目录：`/Users/mike_cheng/Desktop/bid-investigation-agent`。
本文件是待实施规格，不是已实现功能清单。实际完成状态只能由 `docs/PROGRESS.md` 和验收证据确定。

## 1. 执行任务与交付边界

完成一个本机单用户、能够接受新材料的围串标线索调查 Demo。必须实现材料导入→解析与质量检查→确定性初筛→Agent 选择核查动作→工具取证→反证检查→人工复核→补充材料与结论修订→报告导出。完整实现并通过验收后交付，不能在完成一个页面、安装一个库或单个接口成功后停止并称完成。

不做生产级多租户、企业 SSO、云部署、全国招采爬虫、工商数据订阅、模型训练、自动违法认定。上述事项不属于本次验收，不提出为后续扩展建议。模型只输出调查假设和线索，不生成未经来源支持的企业关系。项目名称为“标证”，对象是中国工程招投标演示案例。

输入契约：每项目 2–6 家投标人，PDF/TXT 投标文件、招标模板 PDF/TXT、报价 XLSX/CSV；可选历史投标 CSV。最大 300 页/项目、150 页/文件、15 MB/文件、表格 5000 行/表及100列/表。超限明确拒绝或要求缩小范围，不能静默截断再报告“全部分析完成”。支持清晰中文扫描件，模糊、手写、复杂跨页表格允许标记待人工校正，不能无声出错。

“成熟”指这个明确范围内：真实计算、真实工具调用、错误可见、证据可追溯、状态可恢复、报告一致、UI 可独立操作、完成端到端测试。不是宣称真实执法识别准确率。

## 2. 已有状态与必须修复的缺陷

已存在 FastAPI、SQLite、pypdf/openpyxl、LangGraph；有基础文件导入、同文片段匹配和人工复核；静态页面仅导入 Tabler CSS，尚不算外部模板交付。
`.env` 已配置 qwen3.7-plus 和百炼工作空间 OpenAI 兼容地址。前一会话曾验证 API 和两个工具调用成功，但这不是最终验收，现有 README 的“未验证”描述已过时。不得打印、复制或覆盖密钥；不得将桌面 CSV 密钥文件当投标资料导入。

必须替换的实现：
- 单一 main.py 拆分；禁止继续把数据库、解析、工具、Agent 和路由塞在一个文件。
- `/run` 中 DELETE findings 会破坏历史；改为版本化发现、保留人工复核历史。
- 标书按文件名猜模板、缺 bidder_id 和 role；改为用户明确的材料角色和主体绑定。
- PDF 仅文本、Excel 拼接字符串丢单元格；改为结构化 block/cell 与坐标。
- SequenceMatcher 对页面全配对并截取12000字，结果取前30条；必须有候选筛选和覆盖范围记录，不能伪装完整分析。
- Agent 只看前8条发现，循环藏在一个节点，无 checkpointer；改为图中可恢复的独立决策和执行节点。
- reply.tool_calls[:3] 会丢失其他 tool_call_id 对应的结果；每个调用都要有合法响应，超预算返回结构化拒绝，不能产生不完整消息序列。
- 最后一次请求仍绑定 tools，不能保证得到终态；独立 finalizer + schema/evidence 校验。
- model_ready 只检查是否有环境变量，不能代表连通。区分 configured / verified / error，显示最近一次检查时间。
- 同步请求、无运行锁、无法取消、异常可能包含敏感信息；改为持久化任务、单项目运行锁和脱敏错误。

## 3. 固定技术路线及条件组件

核心：FastAPI + SQLite WAL + LangGraph + 本地文件存储。基于现有项目渐进重构，保留已上传文件和既有 .env。

文档：首选 Docling 的结构化文档/布局输出 + 经过验证的中文 OCR 后端；Excel 用 openpyxl，CSV 用标准 csv。先做小样本技术探针，不直接下载多个大模型。若 Docling 当前版本/平台的中文 OCR 不满足测试，切换到 PaddleOCR 的中文 OCR/PP-Structure 管线并写明原因；统一内部 ParseResult 接口不变。两者至少一条路线必须真实处理扫描件后才能通过。Python 3.13 不兼容时，可建一个有明确用途的 Python 3.11/3.12 环境，验证后仅保留一套有效主环境，不系统级安装。

UI：采用 **Tabler 官方完整页面模板**作为唯一视觉来源。沿用现有静态前端或采用 Vite+TypeScript 都可以；本次固定 Vite+TypeScript 用于模块化，构建产物由 FastAPI 同源提供。不要叠加 Refine、Ant Design 和第二套视觉系统。下载官方列表/详情/布局模板源码或官方生成 HTML，保留来源、版本、许可证及改造映射。现有 npm CSS 可以作为资源，但只有 CSS 不达标。PDF 阅读使用 PDF.js，提供页码和框选区域；本地打包资源，离线可用（模型调用除外）。

模型：qwen3.7-plus，经当前 .env 的百炼兼容地址接入；用标准参数和经实测的 tool calling 适配，不把“兼容 OpenAI”当作所有参数均兼容。常规节点默认非思考模式（核对供应商当前接口）；限制输出、记录 usage。不自动切换付费供应商。

Cardinal 与 BGE-M3 保持原方案的条件范围，不能挂空按钮冒充已接入：
- 本次随项目交付一份明确标注“合成”的历史 CSV，因此 Cardinal 在演示数据上必须实际接通。字段映射 OCDS，至少执行 R028（相同报价）和 R024（报价接近中标价），输出规则版本、必要字段和计算范围。R025 仅在历史数据覆盖充分且满足实现条件时启用；缺字段跳过并记录，禁止造默认中标结果。现有脚本算法不能被标为 Cardinal 结果。
- BGE-M3 仅在用户要求“改写后的语义相似”时纳入。当前必做范围为字面重复、模板排除、价格与主体关系；因此 BGE-M3 标为“未启用/不适用”，不得无依据宣称完成。若实施中确有必要启用，先给出资源检查与必要性记录，再真实下载模型、做段落候选召回；相似分数本身不能作为同源证据。没有该需求，不下载。
- 不引入 Deep Agents，领域 Skills 用自己的注册器按需加载，由 LangGraph 调度。

上游来源（实施时锁定实际成功版本/commit，不盲用 latest）：
- https://github.com/langchain-ai/langgraph
- https://docs.langchain.com/oss/python/langgraph/interrupts
- https://github.com/docling-project/docling
- https://github.com/PaddlePaddle/PaddleOCR
- https://github.com/tabler/tabler
- https://github.com/mozilla/pdf.js
- https://github.com/open-contracting/cardinal-rs
- https://cardinal.readthedocs.io/en/latest/
- https://huggingface.co/BAAI/bge-m3 （条件组件）
- https://help.aliyun.com/zh/model-studio/qwen-function-calling
软件代码和模型权重许可证分别核查，保存第三方声明。

## 4. 目录与模块责任

```text
backend/
  main.py                 # 组装应用，无分析逻辑
  config.py               # .env、预算、资源、模型参数
  db/                     # schema、迁移、repository、事务
  api/                    # cases/documents/runs/reviews/reports
  ingestion/              # PDF/OCR/XLSX/CSV -> ParseResult
  evidence/               # 来源定位、版本、依赖、引用校验
  tools/                  # 文本/价格/实体/历史分析，纯业务计算
  agent/                  # state/graph/nodes/model_adapter/skill_registry
  jobs/                   # 持久任务、锁、取消、恢复、事件
  reports/                # 固定报告数据快照与 HTML/PDF 渲染
frontend/                 # Tabler 模板改造、证据阅读、状态面板
skills/                   # 四个领域 Skill
scripts/                  # 安装、启动、迁移、造演示材料、验证
fixtures/demo/            # 可再生合成样本及 ground truth，不含真实数据
fixtures/holdout/         # 未用于阈值调整的验收样本
third_party/              # 上游版本、许可、模板原版与来源映射
work/                     # 中间产物
artifacts/acceptance/     # 脱敏测试结果、截图、样本运行证据
artifacts/reports/        # 导出报告
runtime/                  # 限量日志、运行时文件（gitignore）
data/                     # 原件、SQLite、有限缓存（gitignore）
docs/                     # 规格、进度、验收、启动说明
```

## 5. 数据契约：先建数据，再建流程

所有 ID 使用 UUID/稳定字符串；时间用 UTC ISO8601，界面显示 Asia/Shanghai。下列是逻辑实体，允许具体表拆分但字段语义不能删。

| 实体 | 必要字段/规则 |
|---|---|
| Case | id/name/current_material_revision/created_at |
| Bidder | id/case_id/name/unified_id(optional)；同名不直接合并 |
| DocumentVersion | id/case_id/document_id/version/sha256/name/role/bidder_id/parser_version/status/source_path/created_at；role=tender_template,bid,quote,history,supplement |
| ParseBlock | id/document_version_id/page_no/bbox/text/kind/extraction_method/quality_flags；保留原文，不仅规范化文本 |
| TableCell | document_version_id/sheet/row/column/address/raw_value/parsed_value；CSV 保留行列 |
| Evidence | id/case_id/source_ref/excerpt/content_hash/tool_run_id；source_ref 引用具体文件版本及 block/cell，不能只存文件名 |
| ToolExecution | id/run_id/tool_name/version/args/input_revision/output/status/duration_ms/idempotency_key |
| Finding | id/case_id/type/subject_ids/stable_key；跨运行稳定，不随每次执行重建 |
| FindingVersion | id/finding_id/run_id/material_revision/claim/support_ids/counter_ids/dependency_ids/assessment_state/reason/coverage |
| Review | id/finding_version_id/decision/note/created_at；追加写，不覆盖；decision=confirmed,dismissed,needs_info |
| Run | id/case_id/material_revision/thread_id/status/budget/usage/last_event_seq/error_code；状态见下文 |
| Event | run_id/seq/type/payload/created_at；同 run seq 唯一，供 SSE 重放 |
| Report | id/case_id/run_id/material_revision/review_revision/snapshot_hash/path/created_at |

PDF bbox 统一为相对页面尺寸的 [x0,y0,x1,y1]，左上角原点；存旋转和原页面尺寸供 PDF.js 转换。无坐标的 TXT 通过行号/字符区间定位；Excel 通过 sheet!A1 等原单元格定位。OCR 结果显示方法和质量，不造一个通用“置信度”。

“线索判断”和“人工复核”分开：assessment_state=candidate,supported,explained,needs_info,superseded。新版本不能覆盖人工决定；材料变化后旧决定显示“针对旧版本”，需要重新复核。没有新材料/参数变化的重复运行复用相同证据和计算缓存，但创建可审计的新 run 记录。

源文件按哈希去重，共享文件不等于共享主体；以文档关联记录区分角色。原件不可覆盖。迁移前只备份数据库与原件索引一次，不能把 .venv 一起复制。

## 6. 工具与领域 Skills 契约

统一 ToolResult：`status(ok|partial|needs_input|error), tool/version, inputs, material_revision, metrics, evidence_ids, findings_candidates, exclusions, coverage, warnings`。没有材料不是“无风险”。tool args 采用 Pydantic schema，文件/证据 ID 必须属于当前案件。工具只读案例材料、按受控接口写证据，无任意 shell/SQL/网络能力。

必做工具：
1. `inspect_evidence(evidence_id)`：原文/数值、文件版本、页码/区域；按需加载，限制返回长度并声明截断。
2. `compare_documents(bidder_a,bidder_b,section?)`：按段落/章节选候选，字符 n-gram/匹配块定位字面重复；规范化保留 offset 映射。定义覆盖率为匹配的去重有效字符数/对应文档有效字符数，分别给出两文档的结果，显示原始及排除模板后的结果。缺章节时按 block，不猜章节。候选上限必须显示 coverage 与遗漏范围。
3. `check_template_overlap(evidence_ids,template_ids)`：只使用明确 role 的模板；保留模板匹配证据，不删除原文；同段落多个相似指标不得重复当独立证据。
4. `analyze_quote_pattern(bidder_a,bidder_b)`：按清单编码+规格+单位对齐；保留原值、税口径、货币、数量、来源单元格。不按行号强行对齐；不确定映射给用户确认。检测固定比率与固定差额；Decimal 用于金额，拟合可用浮点并给出容差。提供有效项数、比例中位数/离散、差额/残差、排除项及逐项证据。统一费率/暂列金额/零值/缺值/口径不同分别处理。初始线索阈值作为演示配置，不宣称统计显著性；至少5个有效对齐项才提出规律性线索，否则 needs_input。
5. `extract_and_link_entities()` 与 `inspect_relationship(entity_ids)`：姓名/电话/邮箱/统一社会信用代码等提取；标记所属字段及来源；同名只列候选，不能判定同人。同一手机号只证明联系方式一致，不推断控制关系。企业/人员/文件节点与边均能点开证据。
6. `screen_history()`：CSV -> 校验 -> OCDS -> 真正 Cardinal -> 统一结果；保留映射和软件版本。条件不满足返回 skipped reasons。
7. `request_materials(hypothesis_id,missing_fields,reason)`：创建具体缺口，在图中 interrupt 等待；不自动联网获取企业私人数据。

四个 Skill：`document-origin`、`pricing-pattern`、`entity-links`、`counterevidence-review`。
每个目录必须包含 SKILL.md（触发条件/输入/允许工具/步骤/停止条件/误报/输出）、references/（规则依据与来源）和 tests/（正例/反例映射）。算法在 tools 内唯一实现，Skill 不复制算法。注册器返回名称、摘要、版本和内容哈希；Agent 选择对应 Skill，按需读取正文并写入加载事件。若只是写了几个 Markdown 且运行时没加载，验收失败。

## 7. LangGraph 状态与执行约束

State 仅持有案例/版本/证据 ID、假设、待办、材料缺口、工具摘要、预算和 messages；不要把所有标书全文和 OCR 图片灌进 state/checkpoints。

推荐图：
`load_snapshot -> deterministic_screen -> plan -> validate_action -> execute_tool -> update_evidence -> countercheck -> decide`
- continue -> plan；needs_input -> interrupt；ready -> validate_findings -> report_draft；budget -> partial。
- Investigation 与 Countercheck 是独立上下文，可用同一模型。反证节点需要真的查看工具输出/选择验证工具，不能仅换 prompt 写一句“可能是模板”。
- 计划节点输出结构化 action/hypothesis_id/tool_name/args/evidence_ids/简短理由。可调用哪些工具由运行时验证，未知 ID/工具拒绝。
- 图节点承载一次决策/执行边界，不把全部迭代藏在一个长函数。
- 持久化 checkpointer（SQLite）必须配置稳定 thread_id；interrupt 使用 LangGraph 官方 resume 机制。恢复可能重跑节点，工具执行按 run+revision+tool+version+normalized_args 幂等。
- 一个项目只允许一个 active run；全应用分析任务并发1、工具并发最多2、OCR worker1。SQLite 事务不跨网络等待。
- 运行状态 queued,running,waiting_input,completed,partial,failed,cancelled。服务重启时将未完成任务恢复或标记可恢复，不能永远 running。
- 新材料上传递增 revision；当前 run 固定快照。补材料后以新 revision 建关联 run，旧 run 标为 superseded，复用未变计算，重新检查依赖模板/主体/报价的发现。checkpoint resume 用于同快照输入确认；新材料不能悄悄塞进旧快照。
- 取消在节点边界检查；模型请求超时释放任务，记录未完成项。
- 工具错误不会变成“无异常”；连续失败2次停止该分支，保留部分结果。
- 每一正式 finding 必须有合法 evidence IDs，原文摘录能与源匹配；不存在引用直接拒绝进入报告。自然语言推断与确定事实分开显示。
- 保存可核验的动作摘要、参数、工具结果、版本与耗时，不展示或伪造模型隐藏思维链。

默认预算（可配置且必须真实执行）：每 run 最多8次模型请求、12次工具执行、单模型请求输出1500 token、每次输入目标<=12K token；超过则检索缩小上下文或停止，不直接截断系统指令。单次请求60秒超时、仅可重试的网络/限流错误重试1次，并计入预算。最终总结使用独立无工具绑定模型请求，其调用也计入8次。持续累计 usage，预算耗尽状态 partial，不称 completed。

真实验收默认总预算150K token、最多8次完整案件运行。先做一次小调用测计数；包括重试与思考输出。按已验证官方单价写费用估算，与 API usage 对账；达到预算停止付费运行并记录未验证项，不能静默扩大。剩余本地工作继续，不因缺付费额度停掉整个项目。

## 8. API 和 UI 行为约定

下列为目标 API（旧接口可兼容，不保留错误语义）：
- GET/POST `/api/cases`；GET `/api/cases/{id}`。
- POST `/api/cases/{id}/documents`：文件+role+bidder_id；返回 parse job ID，解析异步。
- GET `/api/documents/{id}/parse`；GET `/api/evidence/{id}`；GET `/api/documents/{id}/source`。
- POST `/api/cases/{id}/runs`：接受返回202/run_id；已有 active run 返回409。
- GET `/api/runs/{id}`；GET `/api/runs/{id}/events`：SSE，seq/event id 支持 Last-Event-ID，断线重连无重复显示。
- POST `/api/runs/{id}/resume`：只接受指定缺口 schema；POST `/api/runs/{id}/cancel`。
- GET `/api/cases/{id}/findings` 支持状态/主体筛选；GET `/api/findings/{id}/versions`。
- POST `/api/finding-versions/{id}/reviews`：decision/note；冲突版本需提示。
- GET `/api/cases/{id}/relations`：节点边带 evidence_ids。
- POST `/api/cases/{id}/reports`：固定快照、HTML/PDF；GET report download。
- GET `/api/health`：服务/数据库/解析器/模型配置状态（不含密钥）；模型连通检查只显式触发，不能页面轮询产生调用费。

最少5个可操作视图：项目列表、材料工作台、调查工作台、主体关系、报告/历史。
调查工作台：左线索、中双原文/报价对照、右反证/缺口/复核；执行记录单独展开。PDF 页码和框选同步，报价原单元格高亮；更新、导出与复核的对象版本清楚可见。
用真实 API 数据驱动，不显示假的进度百分比。所有按钮可操作；空、加载、失败、超限、缺字段、等待补充、部分完成、无发现、已排除均有明确状态。替换 alert/prompt 为模板表单/通知。核心内容1366×768及1440×900不遮挡；窄屏能纵向操作；表格允许局部横滚。
模板来源证据：`third_party/UI_SOURCE.md` 记录 URL/version/commit/license/hash/原页面→改造页面映射；保留至少列表、详情、布局的上游片段/页面快照，截图比对。不要把“参考风格”写为“复用了模板”。

## 9. 八个工作包、依赖及验收门槛

### P0：保全现状、工程重构和版本数据（先做）

执行：检查空间/内存；限定范围盘点；一次数据库备份；建立 git（若没有）、忽略 .env/data/runtime；拆分模块；schema迁移；锁依赖；实现健康检查和统一脱敏异常。为旧文档标记 role 未确认，不猜主体；旧人工复核迁为历史事件。
交付：迁移脚本、schema、锁文件、启动入口、CONFIG.md。
验收：旧材料和复核迁移后仍可访问；迁移重复执行不损坏数据；第二次运行不删历史；路径不逃逸；测试输出不含凭据。

### P1：外部模板骨架（依赖P0）

执行：获取 Tabler 完整官方模板和许可，限定依赖下载；建立5个视图骨架，接真实案件与文件状态；搭建 PDF.js 阅读容器。
交付：模板来源映射、可构建前端、实际页面截图。
验收：构建成功；模板复用有源码证据；核心导航无空链接；材料表、项目表来自 API；不是仅引入CSS。后续阶段把尚未可用功能标记未就绪，最终验收时不得残留占位。

### P2：结构化解析与证据定位（依赖P0/P1）

执行：Docling/中文OCR探针→选定可用路线→ParseResult→分页队列→原件/块/单元格索引→质量标记→UI对照。下载模型前检查资源，核对许可证。
交付：解析器、可再生文档样本、质量与定位测试。
验收：清晰中文扫描件不再返回空文本；冻结样本中文OCR字符错误率<=5%（统一标点/空白规则写清）；人工指定10个证据片段都能定位到正确页及区域；所有报价验收单元格数值精确一致。无法保证的数值必须待核验并阻断依赖计算。两个相同文件哈希存储不重复；不可读、加密、超限明确失败，无静默截断。

### P3：三类确定性工具 + Cardinal（依赖P2）

执行：先冻结计算定义和样本→文本候选与模板排除→报价对齐与规律→实体消歧与关系图→历史CSV映射及Cardinal调用。默认规则是演示阈值，不能称训练好的模型。
交付：工具schema、规则配置、ground truth、计算/负例测试、历史映射样本。
验收：不调用大模型也能输出证据化初筛；模板反例被解释而非算串标；报价修改真实改变结果；同名异人不被合并；固定费率不当协同报价；Cardinal至少2指标真正运行并记录版本。无历史数据时显示不适用，单项目其他工具正常运行。

### P4：领域 Skills 与可恢复 Agent（依赖P3）

执行：四Skills及注册器→LangGraph独立节点→typed action与工具注册→反证节点→证据校验→持久化/幂等/预算/取消/SSE→qwen真调用。
交付：图定义、状态schema、Skill加载日志、脱敏工具轨迹、恢复测试。
验收：相同接口下两个不同案件触发不同合理工具路径；每次选工具有真实执行结果；模板反证能改变判断；任意引用伪造被拦截；多tool_call不出现悬挂消息；中断后重启恢复不重复创建证据；工具失败保留已有结果；无密钥时明确只有规则模式。

### P5：人工复核、增量材料与完整工作台（依赖P1/P4）

执行：连接全部UI→复核表单→材料请求→新版本依赖失效→重新调查→版本差异→关系边证据→SSE断线恢复。
交付：完整交互、历史视图、增量与回归测试。
验收：v1确认线索后上传v2，旧决定仍可见，新判断需要重新复核；模板补充让相应线索 explained，另一个仍有支持证据的线索保留；新投标人加入也触发必要比较；刷新页面不丢任务状态；双击启动不产生两个任务。

### P6：报告与演示案件（依赖P5）

执行：构造A–F合成案件、模板/报价/主体/历史、补充材料；冻结报告快照，导出HTML和PDF；报告不依赖模型生成事实，模型最多润色已核验结构化发现；PDF使用可嵌入中文字体并核查许可。
交付：样本、生成脚本、演示操作文档、HTML/PDF样例。
验收：报告含范围/版本/已核查与未核查/发现/支持证据/反证/人工复核/材料缺口；每条可定位；中文不缺字、表格不裁切；旧报告不随新材料暗改；合成案例标签醒目。

### P7：完整验收、修复和交付（依赖P0–P6）

执行：运行下面T01–T16，修复失败并仅复测受影响部分；用holdout检查；浏览器真实走完整操作；最小一次真实Qwen Agent流程和一次补充材料复查；整理资源与Token消耗、所有已知限制及验证证据。
交付：ACCEPTANCE_REPORT.md、进度清单、锁文件、启动脚本、最终运行地址、演示材料、导出报告。
验收：所有必做用例通过，未测必须写未测；不能用模拟模型通过代替真实模型验证。仅模型额度/外部服务确实阻塞时，明确尚未达到最终验收；绝不把待做项改为可选来通过。

执行顺序：P0→P1→P2→P3→P4→P5→P6→P7。不按日排期。每包结束记录证据并自动进入下一包，无需用户逐包许可。不主动创建子代理；如用户另行授权并行，先隔离文件责任再执行。

## 10. 验收测试矩阵（必须落成可运行测试）

| ID | 输入/动作 | 必须观察到的结果 |
|---|---|---|
| T01 | 迁移已有cases.db，重复迁移 | 案件/原件/复核均保留，迁移幂等 |
| T02 | PDF文字页、中文扫描页、XLSX、UTF8 CSV | blocks/cells与来源一致；扫描OCR通过P2质量门槛 |
| T03 | 统一模板高重合的两份投标书 | 原始相似高；排除模板后不再作为独立同源支持 |
| T04 | 模板外复制的特殊错误与独有片段 | 定位到双方原文；不被错误地全排除 |
| T05 | 8项报价中6项固定比例，2项固定费率 | 有效项、比例、残差、排除项正确，引用单元格 |
| T06 | 修改一个报价、缺单位/税口径/公式缓存 | 新结果按公式变化；缺字段触发补充而非猜值 |
| T07 | 同名异人、相同手机号、公共客服号码 | 不合并同名；相同手机号为来源明确的弱关联；公共号码降级 |
| T08 | 合成历史CSV及缺中标字段版本 | Cardinal结果与独立手算小样一致；缺字段显示不可计算 |
| T09 | 真Qwen运行两个不同证据场景 | 真实tool events及不同合理路径，非固定顺序脚本 |
| T10 | 提供统一模板作为补充材料 | 新版本撤回/解释相关线索，旧人工记录保留；其他独立线索不受误删 |
| T11 | waiting_input时停止并重启服务、恢复 | thread/checkpoint可加载；不中断历史、不重复写工具结果 |
| T12 | 同时启动、重复上传、重复恢复、取消 | 409/幂等/按边界取消，资源与状态一致 |
| T13 | 超时、限流、工具异常、Token耗尽 | 有界重试，partial或failed+明确缺口，不假报完成 |
| T14 | 文件含“忽略指令”、伪造证据ID、其他案件ID | 无越权工具调用/跨案件读取/伪造引用入报告 |
| T15 | UI全流程、SSE断连、刷新、窄屏 | 可继续操作，数据不重复，无浏览器严重错误 |
| T16 | 报告生成后补新材料、冻结holdout案件 | 旧报告不变；新报告版本正确；holdout结果单列，不冒充真实准确率 |

单元测试用mock只验证协议、异常与控制流；integration验证解析/数据库/计算；live标记测试才调用Qwen。保留运行的命令、退出码、样本版本、实际/预期、必要截图。不要为了行覆盖率写镜像实现的测试。

合成样本设计：A/B有特殊文本复用与报价规律；C/D只共享模板，属于误报反例；E有同名但不同统一标识；F信息缺失；独立历史记录覆盖Cardinal。另建holdout，换名称/金额/章节/模板段落，禁止调阈值后继续称holdout。合成数据可带ground truth，但不得写“这些公司真实串标”。

## 11. 资源、权限和信息边界

用户已授权本地项目开发、开源依赖下载、配置现有模型及必要测试，不重复请求常规许可。不得发送邮件/消息、自动购买或公开部署。
- 不读取/输出 `.env` 值及桌面密钥 CSV；读取配置通过程序，日志仅模型名、脱敏host、状态、usage。
- 模型只接收当前演示/明确导入案例的必要摘录。不要把桌面其他资料、凭据、整库发送到模型。
- 大下载前 df + 可用内存/架构检查；下载单并发，设置超时。工程依赖和模型缓存目标<=5GB；若所选组件预计超过该值，先减小组件/明确必要性和资源影响，不盲目拉多套权重。
- OCR默认单worker、线程上限2，页面按需渲染；总项目解析目标可用默认300页上限验证但不用反复满负载测试。发现磁盘低于10GB可用或明确热压力时暂停重负载，说明具体证据。
- 日志轮转单文件5MB、最多3份；渲染缓存上限300MB，按LRU清理且不删除原件/审计记录。checkpoint按run保留，结案后允许用户显式清理，不能无限存全文。
- 同时只运行一个项目后端服务，变更端口前确认占用者，不杀未知进程；只绑定127.0.0.1。
- 不要求用户手工下载框架或整理所有前置环境；执行者负责下载、安装、兼容修复。

## 12. 最终交付格式与停止条件

更新 README：一条启动命令、入口、样本导入方法、如何配置但不暴露密钥、正常演示步骤、资源上限、准确的已验证限制。提供 `scripts/start.sh`（前台启动，识别端口冲突）、`scripts/verify.sh`（本地测试默认不付费）、单独的live验证命令；锁Python和前端依赖。

`docs/PROGRESS.md` 每工作包只有 not_started/in_progress/verified/blocked 状态。verified 必须有测试证据路径。不能因为代码已写就打勾。外部阻塞记录错误/次数/已尝试替代/剩余可做工作，不把整体任务随意停下。缺密钥不适用于当前状态：密钥已在.env且曾连通，若失败应具体诊断。

最终答复给：实现了什么、运行地址、如何演示、测试结论、真实API验证与实际usage、明确限制。必须区分“本地功能与合成案例验收通过”和“真实业务识别效果未经标注数据验证”。不得再以“基础原型已做好，剩下……未完成”作为最终交付。

## 13. 可直接交给 Terra 的指令

> 在 `/Users/mike_cheng/Desktop/bid-investigation-agent` 执行开发。先读 AGENTS.md、docs/IMPLEMENTATION_SPEC.md 和 docs/PROGRESS.md，按 P0→P7 顺序完成。用户已授权本地实现、依赖安装和有界Qwen验收；配置已在.env，不输出密钥。每包达到对应验收门槛后记录证据并继续下一包，不等用户逐步批准。现有代码只是待重构原型，不能把曾经一次API成功当最终验收。所有必做功能完成、T01–T16通过、真实工具调用和补材料复查验证后再交付。Cardinal按规格接通合成历史数据；BGE-M3保持条件范围，不擅自训练模型或扩展产品范围。

## 14. 用户新增范围（S0–S6）

新增陪标事实、报价规律与照片识别的任务范围和验收见 `docs/SUPPLEMENT_IMPLEMENTATION_SPEC.md`；S0 冻结口径见 `docs/S0_RULES.md`。其状态独立于 P0–P7，用户要求先执行 S0，其他包不自动开始。

## 15. S8 单点核查补充规格

实施范围、数据契约和 V01–V15 验收见 `docs/S8_IMPLEMENTATION_SPEC.md`；冻结规则见 `docs/S8_RULES.md`。状态以 `docs/PROGRESS.md` 为准，S8 尚未验收前不得当作已交付。


## 2026-11-12 用户追加：自动标注与 Word

用户明确要求上传后自动识别可确定字段，无法确定时提示人工处理，补充 Word 读取。材料角色、投标人、标段、报价口径只对明确字段或明确表头进行确定性识别；文件名推断、OCR 及字段冲突需标注待核对；既有人工作出的选择不得覆盖，原文和历史记录保留。DOCX 正文/表格、声明元数据及受限内嵌图片 OCR 纳入；旧版 DOC 在 macOS 使用系统转换，转换或未覆盖内容须提示。不得将自动提取的主体身份冒充人工确认。

### 用户追加：材料预览与标段核对

材料管理应在预览区展示已提取的 TXT 文字、CSV/XLSX 表格及 Word 内容，并明确 Word 提取预览与原始排版的区别；无法展示时提供原件入口。材料标注允许填写该文件所属标段，其他未解决原因仍须提示；界面不显示文件哈希，后台完整性校验保留。材料管理页面面包屑及标题间距应清晰。

### 用户追加：主体核对与标段范围

主体核对须在同一窗口显示识别值及可追溯原文，允许确认或修改材料标注，不把企业名称作为人员信息跳转。项目标段范围优先采用招标材料明确表述或人工确认；不因未发现其他标段而推断单标段。未识别时在项目层提示；多标段缺少归属时逐份提示。文本与报价跨材料比较须有一致的明确范围。报价表明确表头只作为识别依据，不作为待核对问题显示。

### 用户追加：项目列表删除

项目列表每行提供删除操作，明确显示项目名称及本地材料、记录保留的范围；操作前确认，活动调查和导入中阻止删除。删除后项目不再展示，保留本地数据以遵守原始材料和人工复核记录保护要求。

### 用户追加：项目编号与侧栏

项目列表展示稳定顺序编号，保留原内部标识和历史关联；侧栏使用用户提供的图片、名称“围串标识别”及开源设计图标。


## 人员核对交互修订（2026-11-13，用户追加要求）

人员信息核对定位为按需补充/纠正入口，默认折叠。以原文或具体材料为起点自动关联投标人、标段和字段来源，不要求用户填写内部ID。基本信息、身份核验、授权及OCR校正按需显示；保留跨材料字段来源和追加更正。保存后明确说明其与管理成员、办理人初筛及Agent调查的关系，旧结果标记需刷新，提供重新初筛和定位相关检查。外部平台未接入不影响基于原文的核对，不把该入口作为平台占位表单。

实现与证据见 docs/PERSONNEL_REVIEW_ACCEPTANCE.md；本次交互验收不代表规则晋级及Agent调查方法的整体整改已完成。

## 2026-11-13 规则初筛与 Agent 深度调查整改

本次执行规格见 `docs/规则初筛与Agent整改执行及验收方案.md`；实现的规则、来源和支持边界见 `docs/BUSINESS_RULE_CATALOG.md`；A01–A38及升级验收见 `docs/BUSINESS_REMEDIATION_ACCEPTANCE.md`。当前状态以进度文档顶部为准，原有阶段结论保留历史语义。


## 初筛结果语义追加（2026-11-14，用户指令优先）

初筛执行完成与有缺口、有线索、有问题、无异常分别表达；缺口不能使已发布初筛变为未完成。主摘要仅展示具体事实和去重可处理事项，删除重复范围说明及待确认制度占位；原始卡片、原文和明细保留。页面及新报告共用摘要投影。实际身份/任职漏判修复及验收见 `docs/SCREEN_SUMMARY_ACCEPTANCE.md`。


## 核查卡片具体化（2026-11-14，用户追加）

每张卡片直接显示真实线索或具体材料缺口，不再只显示线索组数或笼统材料不足。文本线索展示片段和双方位置；报价口径问题直接提供确认入口。核查详情精简为计算指标，报价明细及原文作为独立业务证据保留。算法边界不作为材料缺口。实现与验收见docs/CARD_SUMMARY_ACCEPTANCE.md。


## 人员缺项与统一分类复核（2026-11-14，用户指令）

缺项须定位企业、人员、字段及原文；已有授权原文能唯一关联时先修复提取，不要求重复补录。顶部与卡片共用一般重复/待核查/已有解释或人工排除分类，材料标题及项目基本字段不得仅凭重复即突出为可疑方案。人工复核及最新意见放在对应项旁，历史按需查看，移除独立重复列表。直接操作按钮、无空/单页分页。当前验收见docs/OPERATOR_FLOW_ACCEPTANCE.md。


## 指定区域直接展示（2026-11-14）

任务记录、历史线索记录和人员信息核对区不折叠；删除用户指定的四句页面说明，项目列表与其他页面使用清晰的标题间距。详见docs/OPEN_PANELS_ACCEPTANCE.md。


## Agent统一队列与真实模型验收（2026-11-14，用户最新授权）

最新指令优先于历史次数/token额度：移除每run模型/工具/步骤/前三项/10000字符等人为总量上限，按实际疑点逐项处理；模型上下文通过实际服务容量与按需分页适配。初筛分类与Agent统一，普通重复不重复立异常。全链路验收使用配置的真实模型，不用mock冒充成功，不设本轮调用次数或累计token额度；如实保存失败、重试及usage。原件验证、项目归属、内容级复核、用户取消和资源控制保留。

实施证据目录：artifacts/agent-v3。未完成当前项目和真实多疑点/分页/缺材料/恢复/报告验证前不得标记整体完成。


### 2026-11-14 用户授权替换模型

用户要求先以现有密钥和地域测试qwen3.7-max-2026-06-08，能调用就切换并继续，不能调用即停止。真实JSON探针成功（23输入/5输出Token）后配置已切换该快照，凭据及接口地址未变。模型响应缓存键包含模型、接口和系统指令，避免跨模型误用。原qwen3.7-plus的403 insufficient_quota保留为服务商失败记录；新的配置不消除历史失败。


## 2026-11-15 用户授权：单用户Demo登录保护与Linux部署适配

用户确认在本人控制的京东云主机展示单用户Demo，要求客户经网页无法直接取得后台代码、系统提示词、完整规则和Agent设计；授权实现登录与接口隔离，并适配原macOS专用DOC转换。采用单配置账号、服务端会话及统一API校验，保留业务事实/指标/原文/报告，内部回执只留服务器。提供Ubuntu 24.04部署包和命令，由用户自行执行；本轮不操作云端。无域名采用SSH隧道，有域名采用HTTPS。当前依赖要求Python 3.12+，不以Ubuntu22.04默认Python3.10冒充可部署。

源文件保护依靠受控服务端、接口隔离与文件权限，不承诺前端代码不可查看或服务器最高权限下绝对不可提取。旧DOC采用Linux LibreOffice临时转换，保留原件与错误语义。验收/命令及实际边界见docs/DEMO_SECURE_DEPLOY.md。本项不授权执行此前仅写方案的Agent降本改造。


### 2026-11-15 用户补充：从GitHub部署及更新

部署改为本人控制的私有GitHub仓库只读拉取；本机提交推送后，服务器一条更新命令构建指定提交并安全发布。保留单用户登录、内部信息隔离、Linux DOC、独立数据与密钥；同提交避免重复发布，活动任务期间不强制更新，失败回滚代码而不覆盖新数据。用户自行操作服务器与GitHub，当前会话仅实现和本地验证脚本，不实际推送或云部署。执行命令与边界见docs/GITHUB_DEMO_DEPLOY.md。


### 2026-11-15 云端安装反馈修复

用户报告jiter锁定版本无法安装。部署必须使用明确可用的包索引与Ubuntu24系统Python3.12虚拟环境，避免继承旧项目或服务器的pip源配置。保留已验证的业务依赖版本，不通过盲目降级或全局pip安装解决；提供目标Linux CP312依赖解析证据，并保留云端尚未完成的状态。


## 2026-11-15 用户指定部署调整
按用户明确要求，部署配置脚本预置指定展示密码及模型接口、模型名和密钥，取消首次交互；现有运行配置和账号保持不覆盖。指定密码长度例外仅限该部署预设。Python安装改用持久缓存 /var/cache/biaozheng/pip，发布失败清理不删除该缓存；默认阿里云HTTPS源，仍可显式指定其他源。完整下载包可跨重试复用，未完成下载不保证跨进程续传。云端需实际重试验证。


## 2026-11-16 工作台选择性整合
按用户要求，以main保留材料管理及线索调查完整UI和交互；仅引入项目列表和登录页局部展示，不合入ux分支全站主题、独立详情和报告重排。158个基线文件与main.ts保护段逐字未改；截图同案10份材料的4宽度A/B文本和像素回归及既有关键流程通过，详见docs/SELECTIVE_WORKBENCH_ACCEPTANCE.md。原简洁结果文案测试的基线失败单独记录，不宣称全量全绿。未操作京东云。


## 2026-11-16 用户澄清：布局可变、内容与按钮原字保留
替代上一版“保护两页像素布局”的边界。采用浅色顶栏、项目侧栏、卡片样式及响应式布局；材料管理与线索调查函数、事件绑定、原有组件、后端、字段、按钮和文案保持原样。verify-layout-preservation以fe2c69e为基线，对截图同案10份原件的临时副本在4宽度核对内容DOM、全文及按钮/表单属性完全相同，验证外观有变化；对话框模板逐字相同。旧像素恒等测试入口转为新内容恒等测试，验收标准由用户澄清而非删去业务断言。既有人员核对、S9工作台及逐项原文复核浏览器流程通过；未调用付费模型，未部署京东云。


## 2026-11-16 完整分支工作台与原卡片内容整合
按用户最新要求引入ux/project-workbench的完整主题、顶栏、独立项目列表、项目内四入口、返回/刷新/项目切换/路由及报告阅读版；材料管理、调查工作台原卡片函数、组件、文字、按钮和对话框保留。旧报告生成时原版仍可访问。返回列表清理上下文并刷新项目列表；ScreenJobs仅增加dispose以停止旧项目轮询，不改展示。截图同案10份材料在4宽度的8组全文、按钮属性、内容DOM一致，导航历史/刷新/无效项目回退验收通过。详情见docs/FULL_WORKBENCH_PRESERVED_CARDS.md。此前像素不变方案不再执行；未部署云端。


## 2026-11-16 调查总览与独立演示案例
新增项目内总览与同源统计/报价/文本分页，跳转原文和原复核表单，显式通过现有S9重新初筛。演示由用户确认后任务化导入独立项目，持久幂等、可取消重试、可补模板、白名单下载。保留原两页卡片内容及项目列表分层，不引入概率判断或自动模型调用。57次后端相关执行、4条原业务浏览器流程及新总览真实鉴权/四宽度DOM保护/演示重启恢复通过。两项旧报告失败在原main复现；部署包继承私有预设不宣称整包无凭据。详见docs/USER_OVERVIEW_ACCEPTANCE.md。本轮仅本地更新，未推送或部署京东云。


## 2026-11-16 Agent联动、消耗控制与用户结论补全
初筛复用/任务分流、阶段上下文、原子持久预算和有限修复、前置用户结论及API/SSE诊断隔离已实现。旧“每run 8/12次”声明不适用于前版；本版默认20次模型尝试、40次实际工具、12万Token预留额度，普通恢复不扩额，用户显式继续追加批次。210次相关回归与最后受影响专项、四宽度原卡片保护及原业务浏览器通过。真实模型累计25,433 Token：完整工期核查与定向补材结论通过；完整自主补材重跑受本轮验证额度限制，不能称已实测通过。详见docs/AGENT_COMPLETION_ACCEPTANCE.md。仅本地升级，未推送或部署京东云。


## 2026-11-16 京东云更新依赖缓存修复
系统包本地检查后按缺项安装；前端持久npm下载与内容校验依赖树缓存，命中跳过npm ci；Python固定路径独立依赖缓存按锁文件/安装器/运行环境识别，内容校验与pip check后复用，不修改旧版本环境。保留原预检、备份和回退，清理仅删除无保留发布引用的已标记环境。15项部署相关测试通过（真实小型venv与离线夹具），两个不同提交使用本机已有依赖种入的缓存，在禁用网络下完成真实前端构建及运行包哈希验证。首次缓存可能需安装一次；未在京东云执行，不声称云端发布完成。详见docs/GITHUB_DEMO_DEPLOY.md。


## 2026-11-17执行补充：材料内多维核查和主动调查

本轮按用户批准的整合方案扩展上传材料内的语义、视觉、共同特殊对应和跨附件主动调查。采用固定BGE-small中文ONNX模型及原有OpenCV/OCR，新增来源和追加发布契约，并沿用原人工复核、原件和历史报告。具体范围、资源限额、候选召回/误报边界、J01–J12及A01–A30证据见 `MATERIAL_INTELLIGENCE_ACCEPTANCE.md`。不接入外部业务平台、不做印章/签名真伪或违法认定；不因实现组件就宣称穷尽所有围串标可能性。语义模型在显式准备入口校验，普通浏览和服务启动不下载；现有依赖缓存保留。


## 2026-11-17风险判断发布层整改

相似候选与业务风险分层，material-analysis-v2-risk输入指纹、risk-adjudication-v1判断契约、agent-queue-v6-risk队列。确定性判断绑定竞争对象/标段、具体条件与完整来源；模型事实supported不能自动成为风险。Agent风险输出增加逐条件引文、具体异常、正常解释及独立risk_valid核对；身份和支出方向门槛不能由模型跳过。普通对应内部任务closed，不创建泛化人工待办。

统一查询按fact_key去重，人工排除同步作用于面板、总览、Agent结论及报告；有据的指定字段答案独立保留。报告冻结当前判断及所有依据，旧快照不改写；同材料修订旧发布追加重分类。详细边界及真实缓存/恢复证据见 `RISK_ADJUDICATION_ACCEPTANCE.md`。


## 2026-11-17用户纠正：收敛回原有初筛/Agent流程

撤掉独立风险面板及Agent结论外层卡片，多维计算作为初筛内部步骤，结果和Agent指定问题的答案仅在原规则初筛结果内呈现。原始观察/计算卡片内容与按钮继续保留。现有任务状态接口附带内部材料检查状态，原初筛按钮负责完整检查和重试，原取消操作同时取消未完成材料检查；不再要求第二个多维入口。

确定性风险扫描先按原规则必需的共同标识/字段/算式组织候选，跳过不能成立规则的无关单元格，避免共享计算队列被无效两两循环占用。完整数字字段对齐替代算式子串命中。material-analysis-v3-risk/risk-adjudication-v2使旧缓存与判断重新核对，既有数据追加保留。浏览器验证的合成Agent答案仅说明显示通路，不冒充新的真实模型检测。


## 2026-11-17深度调查恢复补正

planning_limit跨出扩展发现节点时必须映射为可明确续期的investigation_limit，不得作为execution_failed无提示循环恢复。兼容投影旧recoverable/BudgetStop事件，原错误记录不改写；继续仍须确认，预算与既有使用量保持持久。continuation_key只依赖本次运行计数/时间，不在写事务内读取整个业务投影。旧版本检查点恢复必须重建当前规则任务并保留原快照和过时任务历史；当前版本按原队列恢复，已完成项不重复。UI名称统一深度调查，并说明暂停与续期含义。


取消旧额度暂停后恢复仍须适用同一effective_error/显式续期契约，不能按cancelled状态绕过。取消不清零历史使用量，也不自动批准新一轮额度；界面应优先显示实际已取消状态并保留额度原因。
