#!/usr/bin/env bash
# Run on the user's Ubuntu host. It never opens the application port publicly.
set -euo pipefail
umask 077
[[ $EUID == 0 ]] || { echo '请使用 sudo bash 执行'; exit 1; }
exec 8>/run/lock/biaozheng-install.lock
flock -n 8 || { echo '已有安装进程，请等待完成'; exit 1; }
bundle=$(realpath "${1:?用法：sudo bash install-ubuntu.sh 部署包.tar.gz}")
installer_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for helper in ensure-system-deps.sh dependency-cache.py; do
 [[ -f $installer_dir/$helper ]] || { echo "缺少安装辅助文件：$helper；请使用完整deploy目录或GitHub更新入口。"; exit 1; }
done
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo '当前锁定依赖要求Python 3.12+；此脚本支持Ubuntu 24.04。22.04请先升级系统或单独配置Python 3.12环境。'; exit 1; }
available=$(df --output=avail -k /opt | tail -1)
(( available > 5*1024*1024 )) || { echo '至少需要5GiB可用空间'; exit 1; }
bash "$installer_dir/ensure-system-deps.sh" python3 python3.12-venv python3.12-dev build-essential libgomp1 libreoffice-writer fonts-noto-cjk ca-certificates
id biaozheng >/dev/null 2>&1 || useradd --system --home /var/lib/biaozheng --create-home --shell /usr/sbin/nologin biaozheng
install -d -m 750 -o root -g biaozheng /opt/biaozheng /opt/biaozheng/releases /etc/biaozheng
install -d -m 700 -o biaozheng -g biaozheng /var/lib/biaozheng/data
stamp=$(date -u +%Y%m%dT%H%M%SZ)
release=/opt/biaozheng/releases/$stamp
[[ ! -e $release ]] || { echo '本次发布目录已存在，请稍后重试'; exit 1; }
install -d -m 750 -o root -g biaozheng "$release"
old=''
stopped=0
finished=0
cleanup_release() {
 result=$?
 if (( ! finished )); then
  if (( stopped )); then
   systemctl stop biaozheng.service 2>/dev/null || true
   if [[ -n $old && -d $old && $old != "$release" ]]; then
    ln -sfn "$old" /opt/biaozheng/current
    systemctl start biaozheng.service || true
    echo '发布失败，已尝试恢复原代码；案件库和账号未回滚。'
   elif [[ $(readlink -f /opt/biaozheng/current || true) == "$release" ]]; then
    rm /opt/biaozheng/current
   fi
  fi
  if [[ $(readlink -f /opt/biaozheng/current || true) != "$release" ]]; then
   rm -rf -- "$release"
  fi
 fi
 python3 "$installer_dir/dependency-cache.py" prune /opt/biaozheng/environments /opt/biaozheng/releases /opt/biaozheng/current || echo '依赖环境清理未完成，已有运行版本保持不变。'
 return "$result"
}
trap cleanup_release EXIT
python3 - "$bundle" "$release" <<'PY'
import hashlib,json,pathlib,sys,tarfile
with tarfile.open(sys.argv[1]) as t:
 for m in t.getmembers():
  p=pathlib.PurePosixPath(m.name)
  if p.is_absolute() or '..' in p.parts or m.issym() or m.islnk():raise SystemExit('不安全的部署包路径')
 t.extractall(sys.argv[2],filter='data')
root=pathlib.Path(sys.argv[2]);manifest=json.loads((root/'release-manifest.json').read_text())
for name,digest in manifest.items():
 p=root/name
 if not p.is_relative_to(root) or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise SystemExit('部署包校验失败')
PY
install -d -m 700 /var/cache/biaozheng/pip
install -d -m 750 -o root -g biaozheng /opt/biaozheng/environments
environment=$(python3 "$installer_dir/dependency-cache.py" python "$release" /opt/biaozheng/environments --group biaozheng)
ln -s "$environment" "$release/.venv"
ln -s /var/lib/biaozheng/data "$release/data"
ln -s /etc/biaozheng/demo.env "$release/.env"
cd "$release"
if [[ ! -f /etc/biaozheng/demo.env ]]; then
 "$release/.venv/bin/python" -m scripts.configure_demo_runtime --output /etc/biaozheng/demo.env
fi
chown root:biaozheng /etc/biaozheng/demo.env
chmod 640 /etc/biaozheng/demo.env
chown -R root:biaozheng "$release"
chmod -R g+rX,o-rwx "$release"
if [[ ! -f /var/lib/biaozheng/data/demo-auth.json ]]; then
 runuser -u biaozheng -- "$release/.venv/bin/python" -m scripts.configure_demo --data-dir /var/lib/biaozheng/data
fi
runuser -u biaozheng -- "$release/.venv/bin/python" -m scripts.prepare_analysis_models --directory /var/lib/biaozheng/data/analysis-models
runuser -u biaozheng -- env BIAOZHENG_OCR_MODEL_DIR=/var/lib/biaozheng/data/ocr-models "$release/.venv/bin/python" -m scripts.demo_preflight --warm-ocr
if [[ -f /var/lib/biaozheng/data/cases.db ]]; then
 python3 - <<'PY'
import sqlite3
c=sqlite3.connect('file:/var/lib/biaozheng/data/cases.db?mode=ro',uri=True)
for table in ('agent_runs','s9_jobs','parse_jobs','user_demo_jobs','material_analysis_jobs'):
 if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() and c.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running','importing','screening') LIMIT 1").fetchone():raise SystemExit('当前有运行任务，拒绝升级；等待结束后重试')
PY
fi
old=$(readlink -f /opt/biaozheng/current || true)
if systemctl cat biaozheng.service >/dev/null 2>&1; then
 systemctl stop biaozheng.service
fi
stopped=1
install -d -m 700 -o biaozheng -g biaozheng /var/lib/biaozheng/backups
install -d -m 700 -o biaozheng -g biaozheng "/var/lib/biaozheng/backups/$stamp"
python3 - "/var/lib/biaozheng/backups/$stamp" <<'PY'
import pathlib,sqlite3,sys
data=pathlib.Path('/var/lib/biaozheng/data')
for p in data.glob('*.sqlite'):
 src=sqlite3.connect(f'file:{p}?mode=ro',uri=True);dst=sqlite3.connect(pathlib.Path(sys.argv[1])/p.name);src.backup(dst);src.close();dst.close()
p=data/'cases.db'
if p.exists():
 src=sqlite3.connect(f'file:{p}?mode=ro',uri=True);dst=sqlite3.connect(pathlib.Path(sys.argv[1])/p.name);src.backup(dst);src.close();dst.close()
PY
# Permanent project deletion also removes its rows from deployment snapshots.
for snapshot in /var/lib/biaozheng/backups/????????T??????Z; do
 [[ -d "$snapshot" && ! -L "$snapshot" ]] || continue
 chown biaozheng:biaozheng "$snapshot"
 chmod 700 "$snapshot"
 find "$snapshot" -maxdepth 1 -type f \( -name '*.db' -o -name '*.sqlite' -o -name '*-wal' -o -name '*-shm' \) \
  -exec chown biaozheng:biaozheng {} + -exec chmod 600 {} +
done
ln -sfn "$release" /opt/biaozheng/current
install -d -m 755 /etc/systemd/journald@biaozheng.conf.d
cat >/etc/systemd/journald@biaozheng.conf.d/limits.conf <<'LOGGING'
[Journal]
SystemMaxUse=100M
RuntimeMaxUse=50M
MaxRetentionSec=7day
LOGGING
cat >/etc/systemd/system/biaozheng.service <<'UNIT'
[Unit]
Description=Biaozheng single-user demo
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=biaozheng
Group=biaozheng
WorkingDirectory=/opt/biaozheng/current
EnvironmentFile=/etc/biaozheng/demo.env
Environment=BIAOZHENG_DEPLOYMENT=1 BIAOZHENG_OCR_MODEL_DIR=/var/lib/biaozheng/data/ocr-models OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_THREAD_LIMIT=1
ExecStart=/opt/biaozheng/current/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8765 --workers 1 --no-access-log --proxy-headers --forwarded-allow-ips 127.0.0.1
Restart=on-failure
RestartSec=5
TimeoutStopSec=150
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/biaozheng/data /var/lib/biaozheng/backups
StateDirectory=biaozheng
LogNamespace=biaozheng
StandardOutput=journal
StandardError=journal
LogRateLimitIntervalSec=30s
LogRateLimitBurst=100
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now biaozheng.service
for _ in $(seq 1 60); do
 if "$release/.venv/bin/python" - <<'PY'
import urllib.request
from dotenv import dotenv_values
from urllib.parse import urlsplit
host=urlsplit(dotenv_values('/etc/biaozheng/demo.env')['BIAOZHENG_PUBLIC_ORIGIN']).netloc
r=urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8765/api/auth/session',headers={'Host':host}),timeout=2)
assert r.status==200
PY
 then
  finished=1
  if [[ -f $installer_dir/prune-releases.py ]]; then
   python3 "$installer_dir/prune-releases.py" /opt/biaozheng/releases /opt/biaozheng/current || echo '旧程序清理未完成，请检查磁盘。'
  fi
  echo '部署成功：应用仅监听127.0.0.1:8765。先使用SSH隧道登录；域名HTTPS按部署文档配置。'
  exit 0
 fi
 sleep 1
done
echo '启动检查失败，请查看 sudo journalctl --namespace=biaozheng -u biaozheng -n 60 --no-pager。'
exit 1
