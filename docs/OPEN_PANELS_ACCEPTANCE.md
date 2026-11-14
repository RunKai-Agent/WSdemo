# 展开区与标题留白调整（2026-11-14）

用户指定的任务记录、历史线索记录及人员信息核对与纠正三个区域改为直接展示，不再使用折叠控件；人员记录随区域加载。其他原文、计算指标等折叠未扩大修改。删除调查工作台、材料管理、项目列表及报告页的四句指定说明，空说明不保留占位。项目列表使用统一标题区样式，上下级标题间隔增至14px，标题行高1.4，操作区换行间距20px。

验证：TypeScript、生产构建、diff检查通过；`artifacts/open-panels/browser.json` 验证三个区域直接展示、人员自动加载、四页面文案删除及390px无横向溢出。人员完整交互回归通过（`artifacts/open-panels/personnel/browser.json`），包括字段、跨材料来源、保存重跑、报告和OCR条件。正式静态升级记录见`artifacts/open-panels/release.json`，只读页面检查见`artifacts/open-panels/live-smoke.json`。

本轮仅前端调整，无付费模型调用，不重启后端、不重跑用户案件。数据库、检查点和22份原件保全。
