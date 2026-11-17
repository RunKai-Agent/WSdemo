# 单用户Demo：登录保护与京东云部署

GitHub部署与后续更新优先使用 `docs/GITHUB_DEMO_DEPLOY.md`；下文保留手工包方式。

日期：2026-11-15。代码及本地验证完成；没有登录或部署到京东云服务器。当前本地8765实例没有在本轮被重启或替换。

适用：服务器由我们控制，客户只登录网页。Ubuntu 24.04、2核2GB、单业务进程、外部模型API；不部署Keycloak、Redis或本地大模型。

## 已实现

- 单个配置账号，无公开注册；密码采用PBKDF2-HMAC-SHA256、600000轮、随机盐，服务器不保存明文密码。
- 服务端随机会话，Cookie为HttpOnly、SameSite=Strict；HTTPS时Secure，退出、超时、改密码均可失效。会话最长8小时，空闲30分钟到期。
- 业务接口统一登录校验；写操作核对Origin和CSRF，登录失败限速。这不是Agent模型/工具调用额度限制。
- 展示账号无法访问原始模型回执、工具回执和报告完整JSON快照；实时事件过滤内部规划、技能、请求编号和原始模型信息；业务JSON移除内部规则/指令/轨迹字段。
- 保留材料、原文、计算指标、调查状态、业务结论以及HTML/PDF报告；内部诊断数据仍保存在服务器，未删除历史审计记录。
- 禁止公开API文档、源码映射及旧静态调试入口；静态发布只包含生产资源。部署模式禁止通过测试配置绕过登录。
- 旧DOC在Linux使用LibreOffice headless转换，隔离临时配置并禁用不可信宏、限制转换时间及输出大小、终止残留进程；不修改上传原件。macOS默认保留textutil，并支持指定LibreOffice路径测试。
- OCR模型缓存配置到可写数据目录，避免程序目录只读导致首个扫描件解析失败。启动预检会初始化OCR组件。

保护边界：客户浏览器可以读取前端资源和已展示的结果，但不会收到完整后台源码、提示词或规则配置。服务器最高权限、完整部署包和私有仓库不得交给客户。LibreOffice临时配置不是完整的恶意文档沙箱；保持服务器和转换组件更新。

## 部署文件

- `biaozheng-demo.tar.gz`：经过白名单打包的运行代码、前端生产资源、规则/技能及运行许可证，约8MB。核心代码和规则仅部署在私有服务器目录。
- `install-ubuntu.sh`及同目录`ensure-system-deps.sh`、`dependency-cache.py`：检查/复用依赖、配置账号/模型、真实DOC/OCR预检、受限服务和失败回滚；`prune-releases.py`保留当前及两个回退版本。不能只上传新版安装脚本而遗漏这些辅助文件。
- `enable-https.sh`：已有真实域名时配置Nginx和证书。
- `SHA256SUMS`：校验以上文件传输完整性。

包内不含运行`.env`、本地案件库、原始材料、Git、设计文档、测试或历史运行产物；用户先前明确指定的私有安装预设沿用，仅供服务器配置，不向浏览器提供，不能声称整个包没有凭据。云端首次安装为空项目；登录后导入用于展示的材料。本轮没有自动上传本地案件。

## 一、本机上传

以下地址来自提供的服务器截图；SSH用户名如果不是root，请替换。不要把密码或API密钥写进命令。

```bash
DEMO_PACKAGE_DIR="/Users/mike_cheng/Documents/Codex/2026-11-13/01a1cfb5-b809-7211-ac74-9a398162eed9-id/outputs/京东云Demo部署"
cp /Users/mike_cheng/Desktop/bid-investigation-agent/deploy/{install-ubuntu.sh,ensure-system-deps.sh,dependency-cache.py,prune-releases.py} "$DEMO_PACKAGE_DIR/"
(cd "$DEMO_PACKAGE_DIR" && shasum -a256 biaozheng-demo.tar.gz install-ubuntu.sh enable-https.sh ensure-system-deps.sh dependency-cache.py prune-releases.py > SHA256SUMS)
scp "$DEMO_PACKAGE_DIR/ensure-system-deps.sh" "$DEMO_PACKAGE_DIR/dependency-cache.py" "$DEMO_PACKAGE_DIR/prune-releases.py" root@111.228.24.171:/root/
scp "$DEMO_PACKAGE_DIR/biaozheng-demo.tar.gz" "$DEMO_PACKAGE_DIR/install-ubuntu.sh" "$DEMO_PACKAGE_DIR/enable-https.sh" "$DEMO_PACKAGE_DIR/SHA256SUMS" root@111.228.24.171:/root/
ssh root@111.228.24.171
```

## 二、京东云终端安装

先检查系统。当前依赖中的NumPy要求Python 3.12以上，脚本针对Ubuntu 24.04；22.04会明确停止，不能直接用默认Python 3.10安装。

```bash
cat /etc/os-release
cd /root
sha256sum -c SHA256SUMS
sudo bash install-ubuntu.sh /root/biaozheng-demo.tar.gz
```

在交互终端按提示输入：

1. 当前模型兼容接口的HTTPS地址。
2. 模型名称，默认`qwen3.7-max-2026-06-08`。
3. 模型API密钥，不回显、不进入命令历史。
4. 展示账号`demo`的密码，两次确认，至少12位；密码不回显。

依赖安装及首次OCR模型初始化需要网络和时间。预检失败则不启动新服务；有旧版本时保持或恢复旧代码，不用旧数据库覆盖新记录。安装脚本不自动运行付费模型调查。

京东云防火墙/安全组：SSH端口22仅允许自己的管理地址。没有域名时不需要开放80/443；**不要开放8765**。应用始终监听`127.0.0.1:8765`。

## 三、没有域名时先用SSH隧道

在本机另开终端，保持此命令运行：

```bash
ssh -N -L 18765:127.0.0.1:8765 root@111.228.24.171
```

浏览器打开 `http://127.0.0.1:18765`，使用刚配置的账号密码。本机18765映射到服务器的8765，不会占用原开发服务的8765。浏览器到本机是HTTP，跨公网部分经过SSH加密；不要改为公网IP的HTTP登录。

## 四、给客户直接通过网址访问

需要一个已解析到这台服务器的域名及可签发证书的条件。域名及部署地区的上线要求应按实际情况确认。将下面域名替换为自己的，服务器安全组开放80/443：

```bash
cd /root
sudo bash enable-https.sh demo.example.com
```

按照证书工具提示完成签发，成功后访问`https://自己的域名`。8765仍不对公网开放；HTTP不会接受登录密码。域名切换失败时不要使用公网HTTP替代，应修复证书/DNS后重试。

## 五、验证与维护

```bash
sudo systemctl status biaozheng --no-pager
sudo journalctl --namespace=biaozheng -u biaozheng -n 60 --no-pager
sudo ss -lntp | grep 8765
```

端口应为`127.0.0.1:8765`。业务日志使用独立journal命名空间，持久日志目标上限100MB、运行时50MB，最长保留7天；不影响其他服务的日志策略。

登录后验证：上传一份DOC、预览原文、初筛、Agent调查及报告；退出后访问材料/报告应要求重新登录。浏览器没有“查看模型输入与结果”的按钮，直接访问内部回执也应被拒绝。

修改展示账号密码：

```bash
cd /opt/biaozheng/current
sudo -u biaozheng .venv/bin/python -m scripts.configure_demo --data-dir /var/lib/biaozheng/data --username demo
```

原会话在下一次接口校验时失效，无需删除案件。账号文件为`/var/lib/biaozheng/data/demo-auth.json`；模型配置为`/etc/biaozheng/demo.env`，不要发给客户。

更新程序时重新上传新包并运行安装脚本；程序与数据分开存放，已有账号和模型配置保留。有运行中的任务时拒绝升级。升级前SQLite备份位于`/var/lib/biaozheng/backups/时间/`，不自动删除历史案件或备份。

## 本地验收与尚待执行项

- 后端全量749次执行通过（含继承重复）；最后部署适配相关专项43次通过。
- 浏览器登录、错误密码、退出失效、390px窄屏、内部回执封锁、SSE过滤、报告HTML/PDF通过。
- 真实模型全链路通过：8次模型请求、4次工具执行，输入13661、输出1601 Token。
- LibreOffice真实DOC往返转换、文字/表格提取和原件不变通过；本机为macOS，调用的是与Linux分支相同的LibreOffice命令流程，不冒充Ubuntu真机验证。
- 发布包解包、哈希、无密钥/案件/源码映射检查，以及包内代码真实DOC、OCR组件预检通过。
- TypeScript、生产构建、Python编译、pip依赖、Shell语法及差异空白检查通过。
- **京东云Ubuntu安装、systemd运行、网络端口和域名证书尚未实际执行。**由用户执行以上命令，脚本在服务器上再验证；云端未完成前不能声称已经上线。
- 2026-11-14的阶段上下文/证据引用/缓存降本方案仍未实施，本轮仅完成登录、设计信息隔离和Linux部署适配。

参考：OWASP密码及会话建议、LibreOffice官方命令行参数。详见仓库`backend/security.py`、`backend/ingestion/legacy_doc.py`及`deploy/`。


## 依赖源安装失败后的重试（2026-11-15修复）

若出现`jiter==0.19.0`找不到分发，先推送本次修复，再在服务器执行`sudo bash /opt/biaozheng-source/deploy/github-update.sh`。新脚本使用Ubuntu的`/usr/bin/python3.12`创建新项目虚拟环境，并在该环境内升级pip、显式选择官方`https://pypi.org/simple`；不继承全局pip.conf、PIP_INDEX_URL、PIP_EXTRA_INDEX_URL等安装源覆盖。

官方版本未降级，现有账号、模型配置、材料和旧项目无需删除。需要自定义HTTPS镜像时，管理员可显式设置`BIAOZHENG_PIP_INDEX_URL`，地址不能包含认证信息；镜像必须具有全部锁定版本。此次已通过全部74包的Linux CP312 x86_64二进制解析和下载验证，云端仍以实际重试结果为准。


2026-11-16：同锁文件的Python环境与前端依赖可跨代码发布复用，系统包满足时不运行apt更新；首次缓存建立和缓存损坏仍可能需要下载。详细目录、校验及回退行为见GITHUB_DEMO_DEPLOY.md末节。


### 材料多维核查模型（2026-11-17）

更新安装器会在切换程序前，以biaozheng用户将固定语义模型准备到 `/var/lib/biaozheng/data/analysis-models`。首次约24MB；完整文件逐哈希检查后跳过下载，普通代码升级不会重下。此模型不进入Git/运行压缩包，服务启动和打开页面不会临时联网。现有pip/npm缓存和锁文件判断保持不变。

准备命令随运行包提供：`python -m scripts.prepare_analysis_models --directory <持久目录>`；隔离网络可用 `--from-directory <已校验模型目录>` 导入，文件逐项校验。模型缺失时界面说明文字语义未评估，其他检查独立完成，不能伪称无异常。新任务也纳入空闲升级保护。当前本机验证不代替Ubuntu真机性能验收。
