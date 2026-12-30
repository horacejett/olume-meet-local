#!/usr/bin/env bash
# 为 OLume 会议系统配置 nginx HTTPS（443 SSL 与 80 HTTP 共存，不强制跳转，保障局域网麦克风 getUserMedia 可用）。
# 用法：sudo ./deploy/setup_https_nginx.sh [局域网IP]   （可选环境变量 OLUME_TRUST_CA=1 同时将根 CA 加入系统信任库）
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "请使用 sudo 运行此脚本" >&2
  exit 1
fi

LAN_IP="${1:-$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.*src \([0-9.]*\).*/\1/p' | head -n1)}"
if [ -z "$LAN_IP" ]; then
  echo "未能自动检测局域网 IP，请作为参数传入，例如：sudo $0 192.168.11.191" >&2
  exit 1
fi

SSL_DIR="/etc/nginx/ssl/olume"
SITE_CONF="/etc/nginx/sites-enabled/olume"
PUBLIC_CA="/etc/nginx/ssl/olume-ca.crt"
mkdir -p "$SSL_DIR"
chmod 700 "$SSL_DIR"
cd "$SSL_DIR"

if [ ! -f ca.key ]; then
  openssl genrsa -out ca.key 2048 2>/dev/null
  chmod 600 ca.key
  openssl req -x509 -new -nodes -key ca.key -sha256 -days 3650 \
    -subj "/CN=olume Local Root CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out ca.crt
fi

openssl genrsa -out server.key 2048 2>/dev/null
chmod 600 server.key
cat > san.ext <<EOF
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,DNS:$(hostname),IP:127.0.0.1,IP:${LAN_IP}
EOF
openssl req -new -key server.key -subj "/CN=olume.local" -out server.csr
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days 397 -sha256 -extfile san.ext 2>/dev/null
rm -f server.csr san.ext
install -m 644 ca.crt "$PUBLIC_CA"

if [ -f "$SITE_CONF" ] && [ ! -f /etc/nginx/olume.bak_pre_https.conf ]; then
  cp "$SITE_CONF" /etc/nginx/olume.bak_pre_https.conf
fi

cat > "$SITE_CONF" <<'NGINX_EOF'
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    listen 443 ssl default_server;
    listen [::]:443 ssl default_server;
    server_name _;

    ssl_certificate /etc/nginx/ssl/olume/server.crt;
    ssl_certificate_key /etc/nginx/ssl/olume/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 210m;
    client_body_timeout 3600s;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;

    location = /olume-ca.crt {
        alias /etc/nginx/ssl/olume-ca.crt;
        default_type application/x-x509-ca-cert;
        add_header Content-Disposition 'attachment; filename="olume-local-ca.crt"';
    }

    location / {
        proxy_pass http://127.0.0.1:5173;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host 127.0.0.1:5173;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_request_buffering on;
    }
}
NGINX_EOF

nginx -t
if systemctl is-active --quiet nginx; then
  systemctl reload nginx
else
  systemctl enable --now nginx
fi

if [ "${OLUME_TRUST_CA:-0}" = "1" ]; then
  cp "$SSL_DIR/ca.crt" /usr/local/share/ca-certificates/olume-local-ca.crt
  chmod 644 /usr/local/share/ca-certificates/olume-local-ca.crt
  update-ca-certificates >/dev/null
fi

echo "HTTPS 已启用：https://${LAN_IP}/（HTTP http://${LAN_IP}/ 与本机 http://localhost/ 仍可正常访问）"
echo "根 CA 证书路径：${SSL_DIR}/ca.crt（在其他电脑浏览器信任此 CA 可免证书警告）"
