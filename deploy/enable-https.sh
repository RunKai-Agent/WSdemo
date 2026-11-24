#!/usr/bin/env bash
# Optional: a real domain must already resolve to this host, with ports 80/443 allowed.
set -euo pipefail
umask 077
[[ $EUID == 0 ]] || { echo '请使用sudo执行'; exit 1; }
domain=${1:?用法：sudo bash enable-https.sh demo.example.com}
[[ $domain =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*\.[a-zA-Z]{2,}$ ]] || { echo '需要真实域名'; exit 1; }
[[ -f /etc/biaozheng/demo.env ]] || { echo '请先完成应用安装'; exit 1; }
apt-get update
apt-get install -y nginx certbot python3-certbot-nginx
cd /opt/biaozheng/current
.venv/bin/python -m scripts.configure_demo_runtime --output /etc/biaozheng/demo.env --https-domain "$domain"
chown root:biaozheng /etc/biaozheng/demo.env
chmod 640 /etc/biaozheng/demo.env
systemctl restart biaozheng
cat >/etc/nginx/sites-available/biaozheng <<NGINX
server {
 listen 80;
 server_name $domain;
 client_max_body_size 310m;
 client_body_timeout 900s;
 server_tokens off;
 add_header X-Content-Type-Options nosniff always;
 location / {
  proxy_pass http://127.0.0.1:8765;
  proxy_set_header Host \$host;
  proxy_set_header X-Forwarded-Proto \$scheme;
  proxy_set_header X-Forwarded-For \$remote_addr;
  proxy_set_header X-Real-IP \$remote_addr;
  proxy_buffering off;
  proxy_request_buffering off;
  proxy_send_timeout 900s;
  proxy_read_timeout 3600s;
 }
 location = /api/auth/login {
  client_max_body_size 8k;
  proxy_pass http://127.0.0.1:8765;
  proxy_set_header Host \$host;
  proxy_set_header X-Forwarded-Proto \$scheme;
  proxy_set_header X-Forwarded-For \$remote_addr;
 }
}
NGINX
ln -sfn /etc/nginx/sites-available/biaozheng /etc/nginx/sites-enabled/biaozheng
nginx -t
systemctl enable --now nginx
systemctl reload nginx
certbot --nginx -d "$domain" --redirect
nginx -t
systemctl reload nginx
echo "HTTPS配置完成后请访问 https://$domain 。服务器的8765端口仍不对公网开放。"
