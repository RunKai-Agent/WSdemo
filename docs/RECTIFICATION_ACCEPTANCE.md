# 标证整改对接及验收记录

日期 2026-11-20

基线 `f49cdacad8ac4ee32716deedb412fbaa1ecadf8e`，GitHub main

规格 [标证整改执行与验收方案](RECTIFICATION_SPEC.md)

## 1. 交互和数据契约

| 功能 | 对接入口 | 数据及行为 |
| --- | --- | --- |
| 当前线索依据 | `POST /api/cases/{case_id}/evidence-index` | 请求 `{"ids":["..."]}`，每批最多 100 个直接来源。响应 `sources` 含来源 ID、文件 ID、名称、投标人、角色、类型、位置。当前批次按需加载。 |
| 单处证据详情 | `GET /api/cases/{case_id}/evidence/{evidence_id}` | 存量证据 ID 保留。材料来源包含原始位置、原文、派生来源和所属上下文，Word 追加章节、表格行列位置。 |
| 局部截图 | `GET /api/cases/{case_id}/evidence/{evidence_id}/preview?start=...&end=...` | 可选原文字符区间，返回 PNG。每次仅渲染一个区域，文本 PDF 在锚点内核验唯一的字符匹配，跨行裁剪，扫描件支持可靠整行区域。位置不可靠返回 422，页面保留摘录及原件入口。繁忙返回 429，可重试。 |
| 原件预览 | `GET /api/files/{file_id}` | 原件受登录保护，PDF.js 使用 Range，材料预览限制画布长边 1600 像素，切换时取消渲染并销毁旧文档。 |
| 线索卡片 | `GET /api/cases/{case_id}/material-analysis` | `items[].source_facts` 按直接材料记录公司名称、文件名、位置、命中事实及证据 ID；精确计算错误附字符区间。相同标段的同一计算错误以实际直接证据聚合；单主体计算错误、文件声明作者一致列入 `pending_items`，`manual_review_required` 标记人工复核。 |
| 作者属性 | `GET /api/cases/{case_id}/files/{file_id}/declared-metadata` | `fields` 独立记录作者、最后修改人及工具属性，`author_sources` 保存 PDF Info/XMP、DOCX 核心属性或 DOC SummaryInformation 原值，`author_status` 为 valid、default、missing、conflict、unreadable。 |
| 人工复核 | 既有 `POST /api/finding-versions/{version_id}/reviews` | 保存确认、排除或需补充及说明。历史版本和原有复核记录仍可查看。 |
| 后台上传 | `POST /api/cases/{case_id}/files/stream?name=...` | 登录及 CSRF 保护，Content-Type application/octet-stream，单份原件直接流式落盘、逐块 SHA-256。返回 202 和 `task_id`、名称、状态、页数，超限信息通过 error 返回。 |
| 任务状态及控制 | `GET /api/cases/{case_id}/parse-jobs/{task_id}`，`POST .../resume`，`DELETE .../{task_id}` | 状态 queued、running、interrupted、completed、failed、cancelled；pages_done、pages_total、result。中断任务从已提交页继续，取消清理暂存。 |
| 旧导入兼容 | `POST /api/cases/{case_id}/files` | 原 multipart 同步形式保留，可使用 background=true 单文件排队。 |

证据弹窗独立于工作台刷新 DOM；关闭、切换项目及来源时取消请求并释放 Blob URL。直接材料与模板或补充依据在选择器内分组，派生记录的父来源需用户主动打开。用户提供的 Sichron Logo 与基线已有图片 SHA-256 完全一致，登录页和顶栏均引用该资源。

## 2. 数据保全和配置

- 新增 parse_uploads、parse_page_checkpoints、material_index_versions 表。原有 files、document_parses、evidence_records、case_finding_versions 及 finding_reviews 采用已有迁移机制保留。导入任务用持久化 ID 关联暂存、页级结果和最终原件；成功发布使用原子数据库事务。服务启动恢复排队任务，临时中断保留检查点。删除项目先取消可取消的导入任务，运行中的任务在页边界停止后可完成清理。
- PDF 独立上限 100 MiB 和 300 页，项目 900 页。其他格式 15 MiB。同步、异步导入均通过该限制。PDFium、OCR、初筛及材料索引共享进程内重任务调度；PDFium 跨线程调用使用共同锁。
- 部署脚本中 Nginx 上传入口为 105m，支持单文件请求流式转发，超时按方案设置。目标部署配置须由现场更新并验证。
- 默认结构分段保留原始字符区间、标题及相邻条款上下文。表格列名、行及单元格证据保持绑定；语义输入使用保守 token 上界 254，另留 CLS/SEP。Winnowing 原文管线不变。设置 `BIAOZHENG_SEGMENTATION=legacy` 后重启并执行核查，可启用旧 220 字符分段；旧来源数据保留且可直接读取。真实 BGE Top-5 对比需要本地模型及固定验收问题集。

## 3. 本地验证结果

| 验收项目 | 结果与范围 |
| --- | --- |
| 基线和品牌 | 已确认远端 main 基线相同，Logo 文件哈希与用户图片一致。 |
| 证据弹窗 | Chrome 158.0.8127.37，本地隔离真实后端，合成三公司 PDF，通过实际网页上传、初筛、20 轮来源切换、单项失败重试、关闭和跨项目隔离。两轮各 20 次切换及完整停留 300,000 ms，P95 点击至可见局部预览分别为 240.75 ms、276.07 ms。最终构建再复跑 20 轮及短停留，P95 279.20 ms；最大同时预览请求 1，未处理页面异常 0。 |
| 命中定位 | PDF 精确公式子串裁剪、同页无关行排除、旋转坐标不足回退、跨项目拒绝及 206 Range 响应经过 API 用例。页面可调局部缩放。 |
| 线索事实 | 三家共同算错及每家直接原文通过浏览器和接口对账；单家计算错误及模板解释通过确定性用例。涉及不同材料的作者原值、来源和复核排除经跨格式 API 测试，合成报告同时保留作者待复核条目。 |
| 元数据 | PDF Info、仅 XMP、Info/XMP 冲突、匿名默认值、大小写和空白、DOCX 作者及跨格式一致测试通过；本机通过 Microsoft Word 生成合成 Word 97–2003 DOC，读取原始 PIDSI_AUTHOR 中文作者通过。 |
| 容量 | 本地 TestClient 原件每份 103,884,922 字节（约 99.07 MiB），300 页，三份共 900 页成功发布，页数无缺漏。上传 0.398/0.324/0.304 秒，解析 8.241/8.594/8.247 秒，进度接口 178 个样本 P95 69.76 ms。样本由文字和 PDF 注释填充构成。此结果仅覆盖本机文本 PDF 的字节、页数和导入压力。 |
| 中断与取消 | 逐页检查点暂停、恢复、临时失败后继续、排队取消、项目删除及暂存清理通过 API 测试。 |
| 结构分段 | 原区间回溯、保守 token 上界、表头/行上下文及新旧索引切换保全通过确定性测试。 |
| 基础回归 | TypeScript 检查、Vite 构建、60 项相关 Python 测试通过（43 项专项回归 + 17 项完整解析和材料批处理回归）（含 PDF/OCR、元数据、上传、整改专项和 60 个冻结判断场景中的参数用例）。Vite 保留既有 500kB chunk 大小提示。 |

实际测试记录及截图在本地忽略目录 `artifacts/rectification/`，包含 browser.json、browser-final-smoke.json、capacity.json、three-company-source.png、materials-author.png、retry-recovered.png。合成 Word 文件、中间数据库及日志不提交。

复现方式（在项目根目录，使用已安装项目依赖的 Python）：

```bash
PYTHONPATH=.:tests PYTHONUTF8=1 BIAOZHENG_TESTING=1 python -m unittest tests.test_rectification.RectificationTests tests.test_p2_api tests.test_s7_metadata tests.test_s7_metadata_api tests.test_p2_parser tests.test_s3_images.ImageParserTests tests.test_risk_adjudication.RiskTests.test_frozen_sixty_scenarios -q
python -m scripts.benchmark_rectification_capacity
cd frontend
npm run build
# PYTHON、CHROME_PATH 可指向本机 Python 和 Chrome，停留默认 300 秒
node verify-rectification.mjs
```

## 4. 尚待目标环境验收

- 当前没有正式 HTTPS 目标地址、原故障澄林市项目及 06、08、09、20 原始指定材料所在位置可供本轮复现。需以正式发布提交，在同一批真实脱敏材料上执行完整验收。
- 2 核 2 GB 目标机的全扫描 900 页、并发访问、CPU/内存/磁盘峰值、冷/热缓存 P95、Nginx 实际 206 及服务进程中止恢复须部署后实测。此轮一页真实扫描 OCR 测试通过，容量测试为文字 PDF。
- BGE 模型资源未在当前 checkout 可用，语义阶段会明确报告未完成。本轮没有执行真实 BGE 前五命中率新旧对比或付费 Qwen 深度调查，相关验收保持待验证。
- 基线已有两个 P3 历史行为指标测试读取 metrics.output 失败，使用未改动的 f49cdac 单独复跑复现同样的 KeyError；未将此项记为通过。正式回归须纳入实际历史记录样本。

当前代码为整改发布候选，可推送 main；上述正式环境验收仍未签署。
