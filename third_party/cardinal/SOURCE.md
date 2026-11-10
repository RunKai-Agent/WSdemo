# OCDS Cardinal

- 上游：Open Contracting Partnership，https://github.com/open-contracting/cardinal-rs
- 发布版：0.0.9，Apple Silicon macOS 官方可执行文件。
- 发布地址：https://github.com/open-contracting/cardinal-rs/releases/tag/0.0.9
- 下载压缩包 SHA-256：`1e9abb27bbb459c00fc0849bbf95e6afb226a08a2a9f5efcb95420f864ee9390`，与 GitHub Releases 官方资产 digest 一致。
- 上游 LICENSE 随可执行文件保留。程序本地调用，不向网络发送招标数据。
- 当前适配器显式映射 UTF-8 CSV 到 OCDS，R024 在演示样本中使用 0.05 的固定阈值；R028 没有阈值。缺字段不补造。
