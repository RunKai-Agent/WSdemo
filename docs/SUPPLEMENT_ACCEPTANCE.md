# S6 补充验收记录：U01–U15

日期：2026-11-11。样本与数据库均为隔离合成数据；不能推断真实项目的准确率或作违法认定。S7 不在本次验收范围。

| 编号 | 结果 | 可运行证据与范围 |
|---|---|---|
| U01 | 通过 | `tests/test_s1_participation.py` 的高价与不同税口径、`tests/test_s6_matrix.py::test_u01_no_comparable_baseline_is_unknown`；缺基准为 needs_input。 |
| U02 | 通过 | `tests/test_s6_matrix.py::test_u02_equal_names_do_not_merge_stable_ids`、`tests/test_s1_participation.py::test_history_contract`；主体按稳定ID区分，共同项目去重，未接入为未知。 |
| U03 | 通过 | `tests/test_s1_participation.py` 的缺件、未提醒、截止时刻及补交测试。 |
| U04 | 通过 | `tests/test_s1_participation.py` 的延期、要求撤销、逾期补交；`tests/test_s5_versions.py` 验证业务版本与旧报告保全。 |
| U05 | 通过 | `tests/test_s1_participation.py` 的放弃与取消、`tests/test_s1_events.py` 幂等更正、`tests/test_s6_matrix.py::test_u05_absence_is_not_withdrawal_and_correction_is_effective`。 |
| U06 | 通过 | `tests/test_s2_pricing.py::test_frozen_patterns` 和随机报价负例；同一结果中的相关模式保留为单条候选，不作为多条独立证据。 |
| U07 | 通过 | `tests/test_s2_pricing.py` 中单位/合价数量、币种/税、公式/OCR未核验、缺项及不足5项；明确口径测试。 |
| U08 | 通过 | `tests/test_s3_images.py` JPEG/PNG/混合PDF；`tests/test_p2_parser.py` 与 `tests/test_p2_api.py` 文字/扫描PDF。混合页提示图片部分未覆盖。 |
| U09 | 通过 | `tests/test_s3_images.py` 校验 EXIF JPEG 方向与10处坐标；`frontend/verify-s3-ui.mjs` 和 `verify-s3-evidence.mjs` 实际定位、缩放及双图查看。 |
| U10 | 通过 | `tests/test_s3_images.py` 模糊待核验、损坏/伪装、像素限制及失败任务；不宣称图像质量自动判定准确率。 |
| U11 | 通过 | `tests/test_s4_quote_review.py` 与 `frontend/verify-s4-ui.mjs`；确认前阻断、逐字段来源、修正重算和旧报告不变。 |
| U12 | 通过 | `tests/test_s1_events.py` 事件重放/跨案件、`tests/test_s4_quote_review.py` 跨材料来源、`tests/test_p0_migration.py` 隔离库两次迁移与历史保留。 |
| U13 | 通过 | `tests/test_s5_versions.py` 新事件失效、模拟模型中断恢复及旧报告；`tests/test_s4_quote_review.py` 修正重算与旧报告不变；`frontend/verify-p4-restart.mjs` 实际进程重启/恢复（模拟模型）。 |
| U14 | 通过 | `frontend/verify-s6-combined.mjs` 同一隔离案件走两份照片、逐字段核验、业务记录、高价初筛、人工复核和HTML/PDF；`tests/test_s4_quote_review.py`、`tests/test_s5_versions.py` 提取PDF文字验证核验报价与业务事实。 |
| U15 | 通过 | `scripts/verify.sh` 全量224次通过（含继承重复），后续新增U01专项及两项PDF断言独立通过；前端 `npx tsc --noEmit` 与 `npm run build` 通过。 |

## 运行记录与限制

- 后端完整输出：`artifacts/acceptance/s6-tests.txt`；五个隔离浏览器测试：`s6-browser.txt`；同案综合案例：`s6-combined.txt`；实际重启测试：`s6-restart.txt`；PDF内容断言：`s6-pdf.txt`。浏览器从临时数据库启动，不修改现有用户案件。
- 照片冻结样本及哈希 `fixtures/demo/s3/SHA256SUMS`、报价样本及哈希 `fixtures/demo/s4/SHA256SUMS`；S0演示/留出样本分别在 `fixtures/demo/s0/`、`fixtures/holdout/s0/`。
- 本次未额外调用付费模型。用户授权后的真实 Qwen 补测见 `docs/QWEN_LIVE_RECHECK.md`，与本地/模拟验收分列。真实模型完整中断后补真实材料并恢复未在补测中验证。
- 业务平台与长期历史未接入；登记业务事件与统一价格反证仍使用 API。OCR、价格异常、同名及业务事实需要人工核验；清晰合成照片识别率不能外推到真实文件。
