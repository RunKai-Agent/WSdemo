# 实施进度

更新：2026-11-09。当前完成的是实施规格编制；成熟Demo实施尚未按此规格验收。

| 工作包 | 状态 | 证据/说明 |
|---|---|---|
| P0 工程与版本数据 | verified | 备份核验、两次迁移、版本基础、API拆分与5项测试；证据：artifacts/acceptance/p0-tests.txt |
| P1 外部模板骨架 | verified | 已移植Tabler页面结构并接入现有API、PDF.js，构建及浏览器检查通过 |
| P2 解析与证据定位 | verified | 冻结合成样本、13项测试与隔离浏览器上传/定位验收通过；局限见P2记录 |
| P3 工具与Cardinal | verified | 三类规则、Cardinal、关联视图和证据已实现；28项回归及隔离浏览器验收通过 |
| P4 Skills与Agent闭环 | not_started | 两个工具曾真调用成功，不等于满足本规格 |
| P5 复核与增量工作台 | not_started | 基础历史已保留，完整增量依赖与版本复核界面未完成 |
| P6 报告与演示案件 | not_started | 缺报告快照、完整样本与holdout |
| P7 总验收 | not_started | T01–T16尚未执行 |

## 已有环境事实

- 项目：`/Users/mike_cheng/Desktop/bid-investigation-agent`。
- 现有虚拟环境 `.venv`，Python3.13；按兼容性探针决定是否需要切换。
- `.env` 已配置 `qwen3.7-plus` 和百炼接口；前一会话已成功验证短文本API及两次工具调用，尚无落盘的最终验收报告。
- 原服务入口 `http://127.0.0.1:8765`；执行前核对进程，不假设一定在运行。
- 不读取或回显密钥值。

## 状态记录格式

每次更新一个工作包，追加：改动文件、测试命令、实际结果、证据路径、未解决问题。verified必须对应工作包全部必做门槛。

## P0 进展（2026-11-09）

- 数据库已使用 SQLite backup 备份，2 个原件哈希与记录一致。
- 配置、数据库、原型图已拆分为独立模块。
- 添加可重复迁移、未确认的材料角色、旧线索快照及复核事件；健康和历史接口可用。
- 锁定当前后端环境，初始化 Git，忽略密钥和数据。
- 迁移与历史测试通过；健康接口和旧案例历史接口调用成功。
- 尚未完成稳定 Finding ID、材料版本与证据结构及完整 API 拆分；原运行接口仍会替换当前线索（触发器留历史），尚不能标记 P0 为 verified。

- 后续改动：重跑改用稳定证据键和线索版本，不再删除当前线索；未再命中的线索标为不活跃。隔离数据库重复运行、复核保留和版本测试通过。材料版本和完整后端拆分仍在进行。

## P0 验收（2026-11-09）

- API、现有Agent、解析器、配置及数据库拆分为独立模块；保留旧接口路径。
- 增加案例材料修订、文档版本和证据基础表；旧文件角色不推断。线索有稳定键与运行版本，不再通过删除线索方式重跑。
- 迁移重复执行两次；原备份中的案件、两份原文件哈希及已有人工复核均已核对保留。
- `scripts/verify.sh`：5项测试通过，覆盖迁移幂等、重跑保留复核、文件ID及符号链接路径检查、API基本流程；输出见 `artifacts/acceptance/p0-tests.txt`。
- 版本结构为后续阶段基础：OCR坐标、证据结构化引用、Agent恢复、材料变动后的复核界面不属于P0验收，仍须按P2/P4/P5实现。

## P1 验收（2026-11-09）

- `third_party/UI_SOURCE.md` 记录固定commit、许可证、源码SHA-256和页面映射；保留上游Astro快照，工作台以TypeScript移植其布局及列表结构。
- 完成项目、材料、调查、主体关系、报告五个视图；后两个明确标识未接入；保留旧版基础调查及复核功能。
- 项目/材料表访问真实API；PDF.js本地打包与页码预览。
- `cd frontend && npx tsc --noEmit && npm run build` 成功。`node verify-p1.mjs` 通过真实项目与材料读取、导航、合成PDF预览及页面异常检查；截图位于 `artifacts/acceptance/p1-*.png`。
- 本包未验收P2的OCR与坐标定位、P4的完整Agent、P5的增量复核和P6报告；PDF预览测试使用临时合成空白PDF。

### P1 补充验收

- 材料列表从API显示已提取/未提取到文本；导入失败及原因持久化并在刷新后可见。
- 浏览器使用临时目录和隔离数据库，真实执行创建项目、上传合成PDF、渲染预览、上传损坏PDF及刷新；无需操作或修改现有用户项目。测试脚本 `frontend/verify-p1-isolated.mjs`，截图 `artifacts/acceptance/p1-real-upload.png`。
- 后端 `scripts/verify.sh` 共6项通过，输出 `artifacts/acceptance/p1-api-tests.txt`。
- UI基于Tabler官方源码手工移植，保留源码及许可，不是直接运行上游Astro应用；关系和报告功能仍为未接入的后续阶段骨架。

## P2 实施与测试

- 本机资源检查：可用磁盘约211 GiB，内存32 GiB；选用RapidOCR/PaddleOCR模型 + ONNX Runtime 与pypdfium2；模型随安装包提供。中文样本图像本地推理成功。
- 结构化解析支持扫描/文字PDF页面、文字区域、CSV行列及XLSX单元格；公式标注待核验，旋转页坐标标为未验证。OCR结果始终标记待核验。
- 工作台已实现上传、解析结果、PDF.js按片段高亮；任务单并发，页数上限和超大扫描页限制，重启状态标为中断；原件哈希去重使用硬链接。
- 冻结合成样本：126字符、编辑距离0，字符错误率0%；10个识别片段的页面与区域坐标自动核对；仅代表合成样本。
- 本地自动测试13项通过，证据 `artifacts/acceptance/p2-tests.txt`；隔离浏览器真实上传扫描件，逐个验证10个高亮；截图 `artifacts/acceptance/p2-scanned-highlight.png`。
- 已核查RapidOCR及其PaddleOCR权重许可并保留声明；pypdfium2、ONNX Runtime声明位于 `third_party/ocr/`。

### P2 最终核验

- 固定样本：`fixtures/demo/p2/frozen-scan.pdf`；126中文字符，编辑距离0；移除空白及中英文逗号句号后计算字符错误率。
- 隔离浏览器真实上传扫描PDF，依次点击10处并检验高亮坐标；截图 `artifacts/acceptance/p2-contact-sheet.png` 已目视复核10处。
- 13项测试通过：`artifacts/acceptance/p2-tests.txt`；涵盖旧材料不覆盖重解析、同一原件硬链接、PDF页数与加密异常、Excel公式待核验。
- 非Docling整套解析：采用RapidOCR对PaddleOCR模型的ONNX实现 + PDFium页面和文本提取；选该路线以兼容本机Python 3.13并控制依赖规模。
- 清晰合成页面通过验收；真实标书识别准确率未验证。旋转PDF页的坐标因未验证明确不高亮；老材料需手动点击解析。服务重启时未完成任务标记中断并需重新导入。

## P3 验收（2026-11-10）

- 规则口径冻结于 `docs/P3_RULES.md`：文本模板排除、Decimal报价计算、主体同名消歧；超上限或缺字段不假称无风险。
- 材料角色由用户标注并留历史，确定性初筛不调用大模型；结果按材料版本保存，变动后显示旧结果需重新计算；支持按证据ID查询案件内原文和来源。
- 接通Cardinal官方0.0.9 Apple Silicon发布包；下载文件SHA-256与官方digest一致，许可证和来源见 `third_party/cardinal/SOURCE.md`。合成数据H1的R024=0.01、R028=1.0；R024采用明确标示的0.05演示阈值。
- 冻结合成材料及预期见 `fixtures/demo/p3/`。`scripts/verify.sh` 共28项测试通过，日志 `artifacts/acceptance/p3-tests.txt`；隔离浏览器实际上传材料、标注角色、初筛、查看证据、刷新恢复及旧结果提示通过，截图 `artifacts/acceptance/p3-screen.png`。
- 文本比较上限单块2000字符、300组合及200万字符对；超出返回partial。报价需明确匹配字段、币种和税口径；规则阈值是演示配置。真实标书效果未以标注数据评估。
- 本包不声称P4 Agent闭环、P5自动增量复核或P6报告已完成。

- P3 增加主体关系可视化：边仅表示字段一致，支持打开原文；隔离浏览器截图 `artifacts/acceptance/p3-relations.png`。
