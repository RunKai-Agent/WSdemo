# 从私有GitHub仓库部署及更新单用户Demo

日期：2026-11-15。此方式替代手工上传部署包；本次完成脚本和本地构建检查，没有提交/推送实际项目，也没有操作京东云。

仓库按当前本地origin配置：`RunKai-Agent/WSdemo`，分支`main`。

**先确认仓库为Private，不给客户仓库权限。**服务器使用该仓库专用的只读Deploy key，不使用写入权限或把个人Token写入克隆URL。源仓库及`.git`保存在服务器私有目录，网页仍只使用白名单运行包。

## 1. 本机先推送新代码

本轮登录、DOC兼容和GitHub部署脚本尚需通过以下命令提交到你的仓库，服务器才能拉取到：

```bash
cd /Users/mike_cheng/Desktop/bid-investigation-agent
git add -A
git commit -m "增加安全Demo登录与GitHub部署更新"
git push origin main
```

现有忽略规则继续排除密钥、案件库、材料、工作目录、前端依赖和运行产物。

## 2. 京东云首次配置只读部署密钥

以下命令在京东云Ubuntu终端执行，支持Ubuntu 24.04。先进入管理员终端：

```bash
sudo -i
cat /etc/os-release
apt-get update
apt-get install -y git openssh-client ca-certificates
umask 077
mkdir -p /root/.ssh
chmod 700 /root/.ssh
test -f /root/.ssh/biaozheng_github || ssh-keygen -t ed25519 -f /root/.ssh/biaozheng_github -C biaozheng-demo -N ''
cat /root/.ssh/biaozheng_github.pub
```

复制显示的**公钥**，在GitHub仓库 `Settings → Deploy keys → Add deploy key` 添加，**不要勾选Allow write access**。不要上传私钥，不要将客户加入仓库协作者。

随后在服务器配置专用SSH别名（首次执行一次）：

```bash
cat >> /root/.ssh/config <<'EOF'

Host github-biaozheng
  HostName github.com
  User git
  IdentityFile /root/.ssh/biaozheng_github
  IdentitiesOnly yes
EOF
chmod 600 /root/.ssh/config
ssh -T github-biaozheng
```

首次连接核对GitHub官方SSH主机指纹再确认；不要关闭主机密钥检查。GitHub认证成功会提示不提供Shell，`ssh -T`也可能返回非零状态，因此与后续命令分开执行。

如果服务器无法连接GitHub的SSH 22端口，可将该别名的HostName改为`ssh.github.com`并加入`Port 443`，重新核对主机指纹；这不需要在服务器额外开放公网入站端口。

## 3. 从GitHub首次安装

仍在服务器管理员终端执行：

```bash
umask 077
git clone --branch main git@github-biaozheng:RunKai-Agent/WSdemo.git /opt/biaozheng-source
chmod 700 /opt/biaozheng-source
cd /opt/biaozheng-source
bash deploy/github-update.sh
```

脚本会：

1. 加更新锁、检查工作区、快进拉取main，检查现有任务和可用空间。
2. 从Node官方HTTPS下载并校验Node 24，仅用于前端构建；缓存构建工具，不更改业务服务为Node运行。
3. 使用确定的Git提交创建隔离快照；按package.json、package-lock.json、Node版本及平台校验持久依赖缓存，命中则跳过npm ci，仅运行512MB堆上限的前端构建。临时源码和包清理，依赖缓存保留。
4. 生成只包含运行内容的部署包，记录提交ID、Node版本及依赖锁文件摘要。
5. 复用Ubuntu安装入口；系统包已满足则跳过apt，Python锁文件和运行环境匹配则复用独立依赖环境。已有账号和模型配置不覆盖。
6. 执行真实DOC转换和OCR初始化预检；完成空闲检查及备份后切换程序，验证服务启动。
7. 失败时恢复原代码或保持原服务，保留账号、密钥、案件与检查点；临时失败版本会清理。

应用仍只监听服务器`127.0.0.1:8765`。部署权限、接口保护、会话与DOC适配沿用 `DEMO_SECURE_DEPLOY.md`；不要求你把模型密钥上传GitHub。

## 4. 无域名访问

本机另开终端：

```bash
ssh -N -L 18765:127.0.0.1:8765 root@111.228.24.171
```

浏览器打开 `http://127.0.0.1:18765`。用户名默认`demo`，密码是首次安装时设置的。此时不必开放服务器公网8765端口。

已有域名且DNS/证书条件就绪时，在服务器运行：

```bash
sudo bash /opt/biaozheng-source/deploy/enable-https.sh demo.example.com
```

把域名替换为自己的，再通过HTTPS网址访问。服务器安全组按HTTPS入口需要开放80/443；SSH管理入口仅允许管理地址。

## 5. 以后更新

本机修改并推送：

```bash
cd /Users/mike_cheng/Desktop/bid-investigation-agent
git add -A
git commit -m "更新Demo"
git push origin main
```

然后在服务器执行这一条命令：

```bash
sudo bash /opt/biaozheng-source/deploy/github-update.sh
```

更新由该命令触发。脚本会自行拉取最新main，使用新提交中的发布逻辑；同一提交且服务正常时跳过重复发布。有运行中的Agent、初筛或解析任务时拒绝更新，任务结束后再执行即可。

保留当前和另外两个程序版本用于回退；清理仅作用于程序发布目录，不沿符号链接删除共享数据。数据库备份不在此清理范围，空间不足会停止更新。现有账号、会话、模型配置、材料及历史记录继续使用原位置。

服务器存在手工改动或分支无法快进时停止，避免覆盖改动；不使用`git reset --hard`或`git clean`。不要在服务器仓库中填写密钥或修改业务代码，模型配置仍在`/etc/biaozheng/demo.env`。

## 6. 确认运行版本

```bash
sudo cat /opt/biaozheng/current/build-version.json
sudo systemctl status biaozheng --no-pager
sudo journalctl --namespace=biaozheng -u biaozheng -n 60 --no-pager
```

`git_commit`应等于你已推送版本的提交ID。GitHub源仓库、运行程序与数据分别位于：

| 内容 | 位置 |
| --- | --- |
| 私有源仓库 | `/opt/biaozheng-source` |
| 当前程序 | `/opt/biaozheng/current` |
| 案件、材料、账号及OCR缓存 | `/var/lib/biaozheng/data` |
| 模型密钥与访问地址 | `/etc/biaozheng/demo.env` |
| 数据库升级前备份 | `/var/lib/biaozheng/backups` |

## 已验证与边界

- 已用隔离临时Git仓库的真实提交完成`git archive → npm ci → Vite → 白名单部署包`，记录了实际提交ID和构建版本；没有提交实际工作仓库。
- 已核对部署包哈希、提交元数据和文件清单，不含Git、密钥、案件或源码映射。
- 任务空闲保护、只读检查、保留当前版本及共享材料不被清理等5项组件测试通过；全部Shell语法和差异检查通过。
- 本次没有修改Agent业务逻辑，不重复调用模型作部署脚本验收；上轮登录保护真实模型与业务验收结果继续保留。
- 京东云Ubuntu、GitHub私库连接、Node官方Linux下载安装及systemd切换尚待用户在服务器执行；本地构建不能替代这些云端检查。
- 本次GitHub连接器未能读取该仓库元数据，不能据此判断仓库可见性；请在GitHub设置中确认Private。本次没有修改仓库权限或创建云端密钥。

参考：[GitHub只读Deploy key说明](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys)、[GitHub SSH主机指纹](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)、[Node官方下载](https://nodejs.org/en/download)。


## 依赖源安装失败后的重试（2026-11-15修复）

若出现`jiter==0.19.0`找不到分发，先推送本次修复，再在服务器执行`sudo bash /opt/biaozheng-source/deploy/github-update.sh`。新脚本使用Ubuntu的`/usr/bin/python3.12`创建新项目虚拟环境，并在该环境内升级pip、显式选择官方`https://pypi.org/simple`；不继承全局pip.conf、PIP_INDEX_URL、PIP_EXTRA_INDEX_URL等安装源覆盖。

官方版本未降级，现有账号、模型配置、材料和旧项目无需删除。需要自定义HTTPS镜像时，管理员可显式设置`BIAOZHENG_PIP_INDEX_URL`，地址不能包含认证信息；镜像必须具有全部锁定版本。此次已通过全部74包的Linux CP312 x86_64二进制解析和下载验证，云端仍以实际重试结果为准。


## 2026-11-16 更新下载与安装缓存

- 系统依赖先通过本地dpkg-query检查，仅缺少软件包时才运行apt-get update/install；正常更新不重复访问软件源。
- 前端依赖目录与npm下载缓存分别位于/var/cache/biaozheng/build/frontend及build/npm。锁文件、package.json、Node版本或平台变化才创建新依赖树；命中时逐文件摘要核验，损坏则重建。保留当前及上一份完整前端依赖树。依赖目录由构建锁保护，构建结束不会删除npm缓存。
- Python依赖位于/opt/biaozheng/environments，按锁文件、安装脚本、Python版本/ABI和平台区分；创建后在固定路径使用，避免移动venv造成入口脚本失效。发布目录.venv链接到已验证环境，更新不会原地升级旧环境。命中时校验内容摘要及pip check，不执行pip install。
- 依赖有变化或缓存校验失败时新建环境；安装失败删除不完整环境，后续发布失败保留旧版本引用的环境。旧程序清理之后，只删除没有任何保留发布引用的已标记依赖环境，案件和OCR缓存不参与清理。
- 首次启用此机制可能需要安装一次依赖来建立独立缓存；旧版本内venv不直接搬动。现有/var/cache/biaozheng/pip下载缓存继续复用，切换失败不会清空下载缓存。
- OCR继续使用/var/lib/biaozheng/data/ocr-models。部署仍保留真实DOC/OCR预检；完整模型复用，不因新程序目录而另设模型目录。
- Git拉取、前端生产构建、哈希核验、数据备份、预检和服务切换仍须执行，所以更新不会变成完全零耗时。同一提交且服务正常仍直接跳过发布。
- 本地测试覆盖真实小型venv复用/损坏重建/失败清理/旧版本存活、系统包缺失判断、前端缓存；两次不同提交的实际生产构建在禁用网络下命中本机种入的依赖并校验包。Ubuntu整机systemd/apt发布尚未在京东云执行，不声称云端验收完成。

验证补充：两项实际子进程构建锁/缓存根目录符号链接保护专项通过；首次冷缓存禁用网络会明确失败，不能把缓存机制描述成首次安装无需下载。


### 材料多维核查模型（2026-11-17）

更新安装器会在切换程序前，以biaozheng用户将固定语义模型准备到 `/var/lib/biaozheng/data/analysis-models`。首次约24MB；完整文件逐哈希检查后跳过下载，普通代码升级不会重下。此模型不进入Git/运行压缩包，服务启动和打开页面不会临时联网。现有pip/npm缓存和锁文件判断保持不变。

准备命令随运行包提供：`python -m scripts.prepare_analysis_models --directory <持久目录>`；隔离网络可用 `--from-directory <已校验模型目录>` 导入，文件逐项校验。模型缺失时界面说明文字语义未评估，其他检查独立完成，不能伪称无异常。新任务也纳入空闲升级保护。当前本机验证不代替Ubuntu真机性能验收。
