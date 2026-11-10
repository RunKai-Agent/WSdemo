# 标证 Demo P7 验收记录

日期：2026-11-10。状态：**本地验收及本轮一次真实 Qwen 完整案例复验通过**。历史真实 Qwen 结果与本轮模拟模型结果分别列示，不互相替代。所有案例和 holdout 都是合成材料，不可作为真实业务准确率。

## 执行结果

- `scripts/verify.sh`：134 次 unittest 测试执行通过（包含继承测试的重复执行），详见 `artifacts/acceptance/p7-tests-final.txt`。未使用模型 API。
- `node frontend/verify-p7-e2e.mjs`：隔离数据库和模拟模型，浏览器上传材料、标注、初筛、SSE 中断及带 Last-Event-ID 重连、暂停确认恢复、人工复核、报告、补模板重算、旧报告不变及 390px 窄屏检查通过；见 `artifacts/acceptance/p7-e2e-final.txt`、`p7-narrow.png`。1440×900 全流程、1366×768 P5 界面也有对应记录。
- `scripts/verify_p7_existing_migration.py`：只读备份现有数据库到临时目录，两次迁移；1 个项目、2 份原件记录、1 条历史复核不变，原件哈希通过；未修改实际项目。见 `artifacts/acceptance/p7-existing-migration.txt`。
- `node frontend/verify-p4-restart.mjs`：隔离服务真实停止和重启后，从浏览器恢复同一检查点，不重复创建证据；使用模拟模型，见 `artifacts/acceptance/p7-restart.txt`。
- 现有 P4 真实 Qwen 混合案例与独立报价案例均完成，走不同路径；分别见 `artifacts/acceptance/p4-mixed-live.json`、`p4-final-quote-live.json`。两项合计输入 28,114、输出 2,823 token，不包含调试。它们执行于本轮 P7 改动前，因此不宣称已经验证本轮代码。
- 用户明确授权追加一次完整案例后，`scripts/verify_p7_live.py` 对本轮最终代码运行真实 Qwen 混合合成案例，状态 completed；文本、报价、主体、历史四类反证执行成功，4条待复核线索；7次模型调用、6次工具执行、输入16,516与输出1,800 token，0次重试。日志见 `artifacts/acceptance/p7-live.json`。按北京地区未缓存原价2元/百万输入、8元/百万输出估算0.047432元，非实际扣费。
- 原实施规格上限为8次完整案例；本轮只在用户授权后增加1次。P4独立报价案例作为另一真实路径的历史证据，未声称它在本轮最终代码上重跑。

## T01–T16 对照

| 项 | 结果 | 证据和边界 |
|---|---|---|
| T01 | 通过 | 临时副本对现有数据库执行两次迁移，原件哈希及旧复核保全；`p7-existing-migration.txt`。 |
| T02 | 通过 | 冻结扫描样本 OCR 与10处坐标、文字 PDF、XLSX、CSV、公式待核验；`p7-tests-final.txt`、`p2-contact-sheet.png`。仅代表合成样本。 |
| T03 | 通过 | 模板唯一重复项排除，原始覆盖率与非模板覆盖率分别验证；`test_p3_tools.py`。 |
| T04 | 通过 | 模板外特殊片段及双方偏移验证；`test_p3_tools.py`。 |
| T05 | 通过 | 八项中六项固定比例、两项统一费率排除、来源与逐项残差；`test_p7_acceptance.py`。 |
| T06 | 通过 | 修改报价后指标变化；单位、税口径和公式缓存缺失作为缺口处理；`test_p7_acceptance.py`。 |
| T07 | 通过 | 同名不合并、联系方式仅作弱线索、公共号码排除；`test_p3_tools.py`、`test_p6_fixtures.py`。 |
| T08 | 通过 | Cardinal 0.0.9 的 R024/R028 与冻结样本期望一致；单独移除 winner 字段后返回需要材料；`test_p7_acceptance.py`。 |
| T09 | 通过，跨版本证据 | 本轮最终代码真实Qwen混合案例见 `p7-live.json`；独立报价路径见 P4 `p4-final-quote-live.json`，其运行版本早于本轮。没有在本轮最终代码上重跑两个案例。 |
| T10 | 通过 | 补充模板后线索被解释、另一线索保留、旧复核保留；API 与隔离浏览器测试均执行。 |
| T11 | 通过 | 实际隔离进程停止和重启，恢复同一 checkpoint；模拟模型，`p7-restart.txt`。 |
| T12 | 通过 | 同时启动仅一个成功、重复恢复拒绝、取消边界及相同原件硬链接去重；涉及材料关联仍保留独立文档身份。 |
| T13 | 通过（模拟异常） | 模拟超时和限流最多重试一次、重试计入预算；双工具错误停止并保留结果；没有制造真实限流。 |
| T14 | 通过（模拟模型） | 包含注入文本的合成材料、伪造/跨案件证据及被篡改原件均受校验；不声称真实模型对所有注入可靠。 |
| T15 | 通过（模拟模型） | 浏览器完整操作、SSE 断开后服务接收游标1、刷新及窄屏；无浏览器脚本错误。 |
| T16 | 通过 | 新材料后旧报告字节不变、新报告版本更新；冻结 holdout 哈希及独立候选、模板反例和主体缺口测试通过。 |

## 运行与边界

- `./scripts/start.sh`；仅监听 `127.0.0.1:8765`。模型凭据来自本机 `.env`，不记录明文。
- 演示材料与导入方法：`fixtures/demo/p6/`、`docs/P6_DEMO.md`；样例 PDF/HTML 为合成临时数据库快照，不能替代实际案例证据。
- OCR 默认单 worker，分析单 worker；每 run 上限 8 次模型请求、12 次工具调用。未配置模型或证据不足时为部分完成，不当作无风险。
- 真实标书识别准确率、召回率和结论语义一致性没有用真实标注数据评估；报告仅供人工复核，不是违法认定。旋转 PDF 未验证坐标不画框。Cardinal 官方二进制当前为 macOS Apple Silicon。
- 截至本次资源检查，`.venv` 约417 MB、前端依赖约140 MB、第三方资源约14 MB，磁盘可用约210 GiB；项目数据和凭据不在版本库中。
