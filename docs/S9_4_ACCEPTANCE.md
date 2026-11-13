# S9-4 结果、来源与报告契约验收

日期：2026-11-13。状态：**verified（S9-4 规定范围）**。

## 实现结果

新增 `s9-result-v4` 契约。每个工具组包含双方文件、企业、标段及文件哈希、解析/标注版本、材料修订、算法版本、状态、已处理/总批次、候选数量或 null、扫描/核验/排除范围和证据引用。双方材料不存在时不虚构文件；缺材料原因保留。

六种必验状态为：尚未执行、正在处理、计算失败、材料不足、已完成无候选、已完成有候选；另有部分完成和历史语义未知。未完成、失败、缺材料、覆盖不全的总候选数为 null，只有完整完成且确实没有候选才为 0。任务级合计也遵循这一规则。轮询读取小型批次摘要，不反复加载完整压缩目录；未发布的完整来源引用明确为未知。

覆盖范围分别记录已扫描规范化字符、已核验精确目录、可信阅读顺序边界、排除来源及模板排除条目。精确目录数量不冒称字符位置对比较数量，也不把指纹命中数量当精确比较次数。

相同规范化正文跨文件聚合，保留全部文件关联。界面中的文本候选数量明确是“代表线索组”，完整极大公共内容目录独立分页，不能把代表片段数量当作完整目录条目数。任意目录内容组均可打开全部出现位置并提交复核，不限于初始代表片段。

完整目录与位置采用快照绑定游标分页，位置保留来源及原文区间，避免展开文件对位置的笛卡尔积。位置可调用现有证据查看器打开；跨案件访问拒绝，游标不匹配、来源失效或旧契约不能查询新目录时明确报错。过期快照可按历史读取，但不能作为当前版本复核。

Agent 初筛和直接工具入口使用同一实现及契约，追踪中未知总量不显示为 0；给模型的摘要保留同一状态和数量语义，引用长度受限时显式注明截取及完整来源所在快照。最终保存的结果不截断。复核稳定键加入内容组标识，避免同一原文块的不同内容相互覆盖。

页面和 HTML/PDF 报告复用契约摘要。报告注明代表线索、完整目录、状态、覆盖、双方材料及版本；保留未覆盖和材料不足说明。旧结果 JSON、旧报告 HTML/PDF 字节及人工意见不重写。旧契约复核作为历史区分，不自动挪用为新契约已确认结论。新旧结果可明确辨识。

## 验收证据

| 项目 | 本轮结果 |
|---|---|
| 六种状态及 partial | 独立断言通过；真实批次未执行/运行/失败时数量为 null |
| 内容目录正确性 | 固定种子随机、周期/重复文本与独立穷举 oracle 的极大内容集合一致 |
| 跨文件不丢关联 | 3 份相同材料合并为同一内容组，保留 3 份来源 |
| 翻页不丢位置 | 42 字重复样本读完长度 30–42 全部 13 组；30 字组共 26 个原文位置逐页读完 |
| 来源及隔离 | 来源接口可打开；跨案件 404、无效游标 409、过期复核 409 |
| 人工复核 | 重算后原意见保留；同块不同正文可独立复核；旧意见保持历史标签 |
| 历史报告 | 实际生成旧版报告，升级并生成新版后旧 PDF 字节保持一致 |
| 新版浏览器 | 内容翻页、位置翻页、原文、保存复核、刷新后复核及报告同契约全部通过，页面错误 0 |
| 既有 S8 浏览器 | 标段、成员线索、原文、刷新、复核和报告回归通过 |
| 任务恢复浏览器 | 真正强杀进程，3 个检查点保留；最终 23/23 批、21 组文本比较、仅发布一次；续跑与无中断结果 JSON 完全一致 |
| HTML/PDF | 合成报告 3 页，文本断言及逐页渲染检查通过；材料不足显示数量未知，全项目标段使用可读标签 |

最终全量回归 **461 次执行通过，64.429 秒**（含继承用例重复执行）；日志 `work/s9-4/regression-final.log`。TypeScript、生产构建、Python 编译、pip check、git diff --check 均通过。测试未调用付费模型。

新增主要测试：`tests/test_s9_result_contract.py`；浏览器：`frontend/verify-s9-results.mjs`。恢复和既有流程在本轮最终代码重新执行，未用上一阶段结果代替。

```sh
PYTHONPATH=.:tests OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python -W error::ResourceWarning -m unittest discover -s tests -q
PYTHONPATH=.:tests OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python scripts/verify_s9_4_pages.py
PYTHONPATH=.:tests .venv/bin/python scripts/verify_s9_4_report.py
PYTHONPATH=.:tests OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python scripts/verify_s9_2.py cases
cd frontend
./node_modules/.bin/tsc --noEmit
npm run build
node verify-s9-results.mjs
node verify-s9-jobs.mjs
node verify-s8-ui.mjs
```

## 有界资源探针

两份共 12,000 字符的重复文本保留 5,971 个完整极大内容组。禁止调用展开全部位置对的方法后，目录首 20 组、末 3 组及位置分页仍成功。首目录页 0.095 秒，末页 0.144 秒，位置页 0.096 秒；最大响应 29,986 字节，进程峰值 RSS 167,231,488 字节。原始数据见 `artifacts/s9-4/page-resource.json`。

该探针验证本阶段分页行为与避免位置乘积展开，不代表 200 万字符整案性能验收。运行时约 207 GiB 可用空间，系统无热压力警告；测试服务器及临时数据库由脚本清理，服务日志维持约 2 MiB 的轮转上限。

## 用户数据及运行服务

历史案例只在可丢弃数据库副本验证，原数据库 SHA-256 在该验证前后相同。正常对照的删除状态只在副本临时解除，原项目未恢复；缺标段的 9 组仍为材料不足。异常案例原 1376/1496 组合完整执行并通过来源验证，不把候选线索当成已证明的异常结论。证据 `artifacts/s9-4/actual-cases.json`。

确认没有运行或排队的 Agent、解析和初筛任务后，先保存 `data/backups/s9-4-before.sqlite`，再安全更新本地 8765 服务。新目录接口已在实际服务 OpenAPI 中确认。升级前后 22 份原件记录、22 份标注及全部既有复核/版本、删除记录、报告的行数及内容哈希一致；历史 screen_runs 原有字段逐条相同。现有用户库没有人工复核和报告行，其非空保全另由合成历史回归验证。证据 `artifacts/s9-4/live-upgrade.json`。

## 交付范围与产物

主要模块：`backend/s9/results.py`、`positions.py`、`checkpoints.py`、`jobs.py`，`backend/api/s9_results.py`，Agent/复核/报告接入，以及 `frontend/src/result_contract.ts`。

紧凑证据位于 `artifacts/s9-4/`：`verification.json`、`browser.json`、`jobs-browser.json`、`s8-browser.json`、`positions.png`、`page-resource.json`、`report-check.json`、合成 `contract-report.html/pdf`、`actual-cases.json` 和 `live-upgrade.json`。

S9-4 已完成；S9-5 报价诊断、S9-6 完整工作台交互和 S9-7 综合规模验收不在本轮验收范围，不因本轮通过而标记完成。
