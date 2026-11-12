# 本机配置

项目从根目录的 `.env` 读取模型服务凭据。该文件必须留在本机，禁止复制进文档、日志或版本库。数据库及备份位于 `data/`，路径均在 `.gitignore` 中。启动命令见 README。

历史事件通过 `/api/cases/{case_id}/history` 查询。线索重跑保留稳定ID和复核记录；材料修订与文档版本表已建立。证据坐标、复核版本关联和增量调查由后续工作包完成。

模型使用兼容 OpenAI 的环境变量：`OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。实际值只写本地 `.env`，不要提交；缺密钥时系统只运行规则并标记部分完成。
