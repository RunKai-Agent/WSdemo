# Qwen 真实模型补测记录

2026-11-11。用户提供 qwen3.7-plus 免费余量截图并授权继续使用；本轮均为本地隔离数据库与合成案例，不发送真实业务材料。截图所示额度不是本轮结束后的实时余额。

## 历史遗漏

P4 的两个不同案件与 P7 混合案件曾经过真实 Qwen 验证，但 S1–S5 更改后的当前版本没有真实 Qwen 验证。S2–S4 的确定性报价、OCR、人工核验本来不依赖大模型，其功能验收不能以模型调用替代。此前中断/恢复完整路径主要以模拟模型验证。真实标书准确率、召回率与法律结论未验证。

## 本轮结果

| 案例 | 结果 | 模型调用 | 输入 / 输出 token | 证据范围 |
|---|---|---:|---:|---|
| S5 仅业务记录，初次 | 等待补材料 | 1 | 878 / 75 | Skill真实加载；模型请求投标文件，尚未执行业务核查 |
| 独立报价 | completed | 6 | 7,615 / 855 | 执行报价核查及反证，1条结论；发生于本轮指令修正之前 |
| P7综合材料 | completed | 7 | 16,893 / 1,877 | 模板、报价、主体、Cardinal历史四类实际反证；发生于本轮指令修正之前 |
| S5 仅业务记录，指令修正后 | completed | 6 | 8,138 / 995 | 两次业务来源检查，实际执行 screen_participation 反证；真实模型 |
| S4 照片报价人工确认后 | completed | 7 | 8,401 / 976 | 两份合成照片经OCR与人工确认，真实模型执行报价反证 |

合计27次模型调用，输入41,925、输出4,778 token，均以项目记录的 API usage 为准，不等同账户实时计费；未计算阿里云缓存及其他用途。首个案例仅显示图的中断结果，脚本直接调用 graph 并未经后台 worker 将 queued 改成 waiting_input，故以 waiting=true 描述，不能当作完整暂停恢复验收。

首个案例显示模型有业务记录候选但先要求补充文件。调整 graph 规划提示，明确在已有业务候选时可先用 screen_participation，补测完成；模型实际先查看两条来源，后由确定性反证计划执行 screen_participation。此项是提示调整后的真实 Qwen 实际工具轨迹，不代表模型主动先选择 screen_participation。

原始脱敏记录：`artifacts/acceptance/s5-authorized-live.json`、`artifacts/acceptance/s5-business-live-retry.json`、`artifacts/acceptance/s4-photo-live.json`。脚本：`scripts/verify_s5_live_authorized.py`，不会覆盖历史 P4/P7 验收文件。真实模型完整中断后补真实材料与恢复流程本轮未执行；照片报价以合成图片及明确人工确认的字段验证，不代表真实材料准确率。无模型的照片OCR与逐字段核验、浏览器及模拟恢复仍以 S3/S4/S5 的原验收为准。

指令调整后 `./scripts/verify.sh` 202次执行通过（包含继承重复），日志 `/tmp/biaozheng-qwen-live-regression.log`。
