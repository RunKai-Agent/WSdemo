# UI 来源与改造说明

- 上游：Tabler，https://github.com/tabler/tabler ，MIT；快照 commit `c86b1ba751b87bb4c4c0dbbde610c3cdc5e106c0`。
- 样式：npm `@tabler/core` 1.7.4，依赖和完整性见 `frontend/package-lock.json`；上游许可保存在 `third_party/tabler/LICENSE`。
- PDF：Mozilla PDF.js，npm `pdfjs-dist` 5.4.624，Apache-2.0，许可保存在 `third_party/pdfjs/LICENSE`。
- `third_party/tabler` 保存固定 commit 的 BaseLayout、DefaultLayout、datatables、datagrid、dashboard-crm、blank、invoice 原始 Astro 源码快照。它们是来源记录，不随项目启动运行。
- 本项目将 DefaultLayout 的 page / sidebar / navbar / page-wrapper / page-body / container-xl 结构移植到 TypeScript；datatables 的 card、card-header、table-responsive、table结构改造为项目列表；datagrid/CRM 的卡片组织改造为材料和线索详情；blank 的 Empty 结构用于缺项目与未接入状态；报告页面现为标识未接入的骨架。实际实现为 `frontend/src/main.ts`，不是将上游 Astro 页面直接编译运行。
- 主体关系视图已接入 P3 字段关联结果和来源；调查报告目前仍为状态明确的骨架。

源码 SHA-256：
ce6e4fbffd065c073cf90482e1b5ee7991d07e3a2e7b6e100e7665eee23f794d  third_party/tabler/BaseLayout.astro
3244d4c9296695b6b7978c9aa6fe26b58e339f92223bb3e4b779db3b0271fbea  third_party/tabler/DefaultLayout.astro
5c79647b32c6a6537262bc07429de14513fbde86767abb8c14555a9f162982f5  third_party/tabler/blank.astro
15157585f42a59ad13e1e452be42cef4e6dc56351bff7fa8837721c0732b7b4b  third_party/tabler/dashboard-crm.astro
1e34d46058014b78a8b9d4bf8c2b931dcf499016c754dd8be8c9b3ae3f16d2c8  third_party/tabler/datagrid.astro
de232e410933733becab9c8fbc708692ae01c71d8a23c68fa5145c5832e4944a  third_party/tabler/datatables.astro
03efa91df380223c95c536b7eb4d00496e706f2e3dc4392b5f78dd9fdbba34d1  third_party/tabler/invoice.astro
21e9d21528005d3d87b46e18ccfe287ad966f9a34fc9bf248c5055e9b9ae3a98  third_party/tabler/LICENSE

- 左侧导航图标：Tabler Icons 轮廓图标，MIT。使用 folder-open、files、search、hierarchy-2、report-analytics；SVG 图形依据 Tabler Icons 公开图标代码，许可见 `third_party/tabler-icons/LICENSE`。
