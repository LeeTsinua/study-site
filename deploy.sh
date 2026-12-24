#!/usr/bin/env bash
# Deploy the Leetsinua one-to-one tutoring site on study.leetsinua.cn.
# Usage: sudo bash deploy.sh
set -euo pipefail

DOMAIN="${STUDY_DOMAIN:-study.leetsinua.cn}"
APP_DIR="/opt/study-web"
CONF_DIR="/etc/study-web"
ENV_FILE="${CONF_DIR}/app.env"
DATA_DIR="/var/lib/study-web"
UPLOAD_DIR="${DATA_DIR}/uploads"
VIDEO_DIR="${DATA_DIR}/videos"
APP_PORT="${STUDY_PORT:-3091}"
APP_USER="www-data"
APP_GROUP="www-data"
SERVICE="study-web.service"
NGINX_AVAILABLE="/etc/nginx/sites-available/${DOMAIN}.conf"
NGINX_ENABLED="/etc/nginx/sites-enabled/${DOMAIN}.conf"
WEBROOT="/var/www/${DOMAIN}"
CERT_NAME="${DOMAIN}"
CERT_FULLCHAIN="/etc/letsencrypt/live/${CERT_NAME}/fullchain.pem"
CERT_PRIVKEY="/etc/letsencrypt/live/${CERT_NAME}/privkey.pem"
CERTBOT_EMAIL="${CERTBOT_EMAIL:-hello@leetsinua.cn}"
TEACHER_USERNAME="${TEACHER_USERNAME:-}"
TEACHER_DISPLAY_NAME="${TEACHER_DISPLAY_NAME:-老师}"

log() { printf '[study] %s\n' "$*"; }
fail() { printf '[study] 错误: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || fail "请使用 root 运行：sudo bash $0"

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ -f "$SRC_DIR/server/app.py" ]] || fail "找不到 server/app.py"
[[ -f "$SRC_DIR/server/manage.py" ]] || fail "找不到 server/manage.py"
[[ -d "$SRC_DIR/pages" ]] || fail "找不到 pages/ 目录"
[[ -d "$SRC_DIR/static" ]] || fail "找不到 static/ 目录"

for cmd in nginx certbot systemctl curl python3 rsync getent ss openssl; do
  command -v "$cmd" >/dev/null 2>&1 || fail "缺少命令：$cmd。请先安装后再运行"
done
getent passwd "$APP_USER" >/dev/null || fail "找不到系统用户 $APP_USER"
PYTHON_BIN="$(command -v python3)"

if ss -ltn "sport = :${APP_PORT}" 2>/dev/null | grep -q LISTEN; then
  if ! systemctl is-active --quiet "$SERVICE"; then
    fail "端口 ${APP_PORT} 已被其他服务占用，请设置 STUDY_PORT 为其他端口后重试"
  fi
fi

log "安装站点程序到 ${APP_DIR}"
install -d -m 755 "$APP_DIR" "$APP_DIR/pages" "$APP_DIR/static"
install -m 644 "$SRC_DIR/server/app.py" "$APP_DIR/app.py"
install -m 644 "$SRC_DIR/server/manage.py" "$APP_DIR/manage.py"
rsync -a --delete --exclude '__pycache__' "$SRC_DIR/pages/" "$APP_DIR/pages/"
rsync -a --delete --exclude '__pycache__' "$SRC_DIR/static/" "$APP_DIR/static/"
chown -R root:root "$APP_DIR"
find "$APP_DIR" -type d -exec chmod 755 {} +
find "$APP_DIR" -type f -exec chmod 644 {} +

log "准备数据目录 ${DATA_DIR}"
install -d -m 750 -o "$APP_USER" -g "$APP_GROUP" "$DATA_DIR" "$UPLOAD_DIR" "$VIDEO_DIR"
chown -R "${APP_USER}:${APP_GROUP}" "$DATA_DIR"

generate_password() {
  "$PYTHON_BIN" - <<'PY'
import secrets
alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
print(''.join(secrets.choice(alphabet) for _ in range(14)))
PY
}

generate_username() {
  "$PYTHON_BIN" - <<'PY'
import secrets
print('tutor_' + secrets.token_hex(3))
PY
}

existing_key=""
existing_model=""
existing_base_url=""
if [[ -f "$ENV_FILE" ]]; then
  existing_key="$(sed -n 's/^DEEPSEEK_API_KEY=//p' "$ENV_FILE" | tail -1)"
  existing_model="$(sed -n 's/^AI_MODEL=//p' "$ENV_FILE" | tail -1)"
  existing_base_url="$(sed -n 's/^AI_BASE_URL=//p' "$ENV_FILE" | tail -1)"
fi

if [[ -n "${DEEPSEEK_API_KEY:-}" ]]; then
  ai_key="$DEEPSEEK_API_KEY"
  key_source="环境变量"
elif [[ "${RECONFIGURE_AI:-0}" != "1" && -n "$existing_key" ]]; then
  ai_key="$existing_key"
  key_source="已有配置"
else
  ai_key=""
  key_source="未提供"
fi
[[ -n "$ai_key" ]] || fail "未找到 DEEPSEEK_API_KEY。首次部署请先执行：export DEEPSEEK_API_KEY='sk-...'"

if [[ -n "${AI_MODEL:-}" ]]; then
  ai_model="$AI_MODEL"
elif [[ "${RECONFIGURE_AI:-0}" != "1" && -n "$existing_model" ]]; then
  ai_model="$existing_model"
else
  ai_model="deepseek-flash"
fi

if [[ -n "${AI_BASE_URL:-}" ]]; then
  ai_base_url="$AI_BASE_URL"
elif [[ -n "$existing_base_url" ]]; then
  ai_base_url="$existing_base_url"
else
  ai_base_url="https://api.deepseek.com"
fi

log "写入配置 ${ENV_FILE}（key 来源：${key_source}，模型：${ai_model}）"
install -d -m 750 -o root -g "$APP_GROUP" "$CONF_DIR"
old_umask="$(umask)"
umask 077
cat > "$ENV_FILE" <<EOF
APP_ENV=production
BIND_HOST=127.0.0.1
BIND_PORT=${APP_PORT}
APP_ORIGIN=https://${DOMAIN}
ALLOWED_ORIGINS=https://${DOMAIN}
DB_PATH=${DATA_DIR}/app.db
UPLOAD_DIR=${UPLOAD_DIR}
VIDEO_DIR=${VIDEO_DIR}
PAGES_DIR=${APP_DIR}/pages
STATIC_DIR=${APP_DIR}/static
COOKIE_SECURE=1
SESSION_TTL_DAYS=30
MAX_UPLOAD_BYTES=8388608
MAX_VIDEO_BYTES=314572800
DEEPSEEK_API_KEY=${ai_key}
AI_BASE_URL=${ai_base_url}
AI_MODEL=${ai_model}
AI_TIMEOUT_SECONDS=240
AI_MAX_OUTPUT_TOKENS=4096
AI_WORKERS=1
EOF
umask "$old_umask"
if LC_ALL=C grep -n '[^ -~]' "$ENV_FILE" >/dev/null 2>&1; then
  rm -f "$ENV_FILE"
  fail "生成的配置包含非 ASCII 字符，已删除无效配置；请检查 API Key 是否含隐藏字符"
fi
chown "root:${APP_GROUP}" "$ENV_FILE"
chmod 640 "$ENV_FILE"

created_teacher=0
created_teacher_username=""
generated_password=""
if ! STUDY_ENV_FILE="$ENV_FILE" "$PYTHON_BIN" "$APP_DIR/manage.py" has-teacher >/dev/null 2>&1; then
  teacher_username="${TEACHER_USERNAME:-}"
  if [[ -z "$teacher_username" ]]; then
    teacher_username="$(generate_username)"
  fi
  if [[ -n "${TEACHER_PASSWORD:-}" ]]; then
    initial_password="${TEACHER_PASSWORD}"
  else
    initial_password="$(generate_password)"
    generated_password="${initial_password}"
  fi
  log "创建首个老师账号：${teacher_username}"
  STUDY_ENV_FILE="$ENV_FILE" \
    TEACHER_USERNAME="$teacher_username" \
    TEACHER_DISPLAY_NAME="$TEACHER_DISPLAY_NAME" \
    TEACHER_PASSWORD="$initial_password" \
    "$PYTHON_BIN" "$APP_DIR/manage.py" init-teacher
  created_teacher=1
  created_teacher_username="$teacher_username"
else
  log "老师账号已存在，保留现有密码"
fi

find "$DATA_DIR" -type d -exec chmod 750 {} +
find "$DATA_DIR" -type f -exec chmod 640 {} +
chown -R "${APP_USER}:${APP_GROUP}" "$DATA_DIR"

cat > "/etc/systemd/system/${SERVICE}" <<EOF
[Unit]
Description=Leetsinua Study (one-to-one tutoring site)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=simple
User=${APP_USER}
Group=${APP_GROUP}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${ENV_FILE}
Environment=PYTHONUNBUFFERED=1
ExecStart=${PYTHON_BIN} ${APP_DIR}/app.py
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=full
StandardOutput=journal
StandardError=journal
SyslogIdentifier=study-web

[Install]
WantedBy=multi-user.target
EOF

log "启动后端服务"
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null
if ! systemctl restart "$SERVICE"; then
  journalctl -u "$SERVICE" -n 80 --no-pager || true
  fail "systemd 服务启动失败，请查看上面的日志"
fi
service_ok=0
for _ in {1..40}; do
  if curl -fsS --max-time 2 "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    service_ok=1
    break
  fi
  sleep 0.5
done
if [[ "$service_ok" -ne 1 ]]; then
  journalctl -u "$SERVICE" -n 80 --no-pager || true
  fail "后端服务没有启动成功，请查看上面的日志"
fi
log "后端已启动：127.0.0.1:${APP_PORT}"

write_http_nginx() {
  cat > "$NGINX_AVAILABLE" <<'NGINX_EOF'
server {
    listen 80;
    listen [::]:80;
    server_name __DOMAIN__;

    location ^~ /.well-known/acme-challenge/ {
        root __WEBROOT__;
        default_type "text/plain";
    }

    location / {
        return 301 https://$host$request_uri;
    }
}
NGINX_EOF
  sed -i \
    -e "s|__DOMAIN__|${DOMAIN}|g" \
    -e "s|__WEBROOT__|${WEBROOT}|g" \
    "$NGINX_AVAILABLE"
  chmod 644 "$NGINX_AVAILABLE"
}

write_ssl_nginx() {
  cat > "$NGINX_AVAILABLE" <<'NGINX_EOF'
limit_req_zone $binary_remote_addr zone=study_api:10m rate=30r/s;
limit_req_zone $binary_remote_addr zone=study_login:10m rate=10r/m;

server {
    listen 80;
    listen [::]:80;
    server_name __DOMAIN__;

    location ^~ /.well-known/acme-challenge/ {
        root __WEBROOT__;
        default_type "text/plain";
    }

    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name __DOMAIN__;
    server_tokens off;

    ssl_certificate     __CERT_FULLCHAIN__;
    ssl_certificate_key __CERT_PRIVKEY__;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:STUDYSSL:10m;
    ssl_session_timeout 1d;

    add_header Strict-Transport-Security "max-age=31536000" always;

    client_max_body_size 16m;
    client_body_timeout 120s;

    gzip on;
    gzip_vary on;
    gzip_types text/css text/plain text/javascript application/javascript application/json image/svg+xml;

    location = /api/auth/login {
        limit_req zone=study_login burst=5 nodelay;
        limit_req_status 429;

        proxy_pass http://127.0.0.1:__APP_PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
        proxy_send_timeout 60s;
        proxy_buffering off;
    }

    location = /api/auth/register {
        limit_req zone=study_login burst=5 nodelay;
        limit_req_status 429;

        proxy_pass http://127.0.0.1:__APP_PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
        proxy_send_timeout 60s;
        proxy_buffering off;
    }

    location = /api/teacher/videos {
        client_max_body_size 512m;
        client_body_timeout 3600s;
        limit_req zone=study_api burst=60 nodelay;
        limit_req_status 429;

        proxy_pass http://127.0.0.1:__APP_PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_request_buffering off;
        proxy_buffering off;
    }

    location ^~ /api/videos/ {
        limit_req zone=study_api burst=60 nodelay;
        limit_req_status 429;

        proxy_pass http://127.0.0.1:__APP_PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_buffering off;
    }

    location /api/ {
        limit_req zone=study_api burst=60 nodelay;
        limit_req_status 429;

        proxy_pass http://127.0.0.1:__APP_PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
        proxy_buffering off;
    }

    location / {
        proxy_pass http://127.0.0.1:__APP_PORT__;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
        proxy_buffering off;
    }
}
NGINX_EOF
  sed -i \
    -e "s|__DOMAIN__|${DOMAIN}|g" \
    -e "s|__WEBROOT__|${WEBROOT}|g" \
    -e "s|__APP_PORT__|${APP_PORT}|g" \
    -e "s|__CERT_FULLCHAIN__|${CERT_FULLCHAIN}|g" \
    -e "s|__CERT_PRIVKEY__|${CERT_PRIVKEY}|g" \
    "$NGINX_AVAILABLE"
  chmod 644 "$NGINX_AVAILABLE"
}

NGINX_BACKUP_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "$NGINX_BACKUP_DIR"
}
trap cleanup EXIT

if [[ -e "$NGINX_AVAILABLE" ]]; then
  cp -a "$NGINX_AVAILABLE" "${NGINX_BACKUP_DIR}/available"
fi
if [[ -L "$NGINX_ENABLED" || -e "$NGINX_ENABLED" ]]; then
  cp -a "$NGINX_ENABLED" "${NGINX_BACKUP_DIR}/enabled"
fi

restore_nginx() {
  if [[ -f "${NGINX_BACKUP_DIR}/available" ]]; then
    cp -a "${NGINX_BACKUP_DIR}/available" "$NGINX_AVAILABLE"
  else
    rm -f "$NGINX_AVAILABLE"
  fi
  if [[ -L "${NGINX_BACKUP_DIR}/enabled" || -e "${NGINX_BACKUP_DIR}/enabled" ]]; then
    cp -a "${NGINX_BACKUP_DIR}/enabled" "$NGINX_ENABLED"
  else
    rm -f "$NGINX_ENABLED"
  fi
  if nginx -t >/dev/null 2>&1; then
    systemctl reload nginx >/dev/null 2>&1 || true
  fi
}

install -d -m 755 "$WEBROOT"
systemctl enable nginx >/dev/null 2>&1 || true
systemctl is-active --quiet nginx || systemctl start nginx

cert_ok() {
  [[ -f "$CERT_FULLCHAIN" && -f "$CERT_PRIVKEY" ]] || return 1
  openssl x509 -in "$CERT_FULLCHAIN" -noout -checkend 86400 >/dev/null 2>&1 || return 1
  local san
  san="$(openssl x509 -in "$CERT_FULLCHAIN" -noout -ext subjectAltName 2>/dev/null || true)"
  if grep -Fq "DNS:${DOMAIN}" <<<"$san"; then
    return 0
  fi
  local wildcard="*.${DOMAIN#*.}"
  if grep -Fq "DNS:${wildcard}" <<<"$san"; then
    return 0
  fi
  return 1
}

cert_exists=0
if [[ -f "$CERT_FULLCHAIN" || -f "$CERT_PRIVKEY" ]]; then
  cert_exists=1
fi

if ! cert_ok; then
  if [[ "$cert_exists" -eq 1 ]]; then
    log "检测到已有证书但不完整、已过期或域名不匹配，将重新申请 ${DOMAIN} 的 HTTPS 证书"
  else
    log "申请 ${DOMAIN} 的 HTTPS 证书（Let's Encrypt）"
  fi
  write_http_nginx
  ln -sfn "$NGINX_AVAILABLE" "$NGINX_ENABLED"
  if ! nginx -t; then
    restore_nginx
    fail "Nginx 配置校验失败（证书申请前）"
  fi
  systemctl reload nginx
  certbot_args=(
    certonly --webroot -w "$WEBROOT" -d "$DOMAIN"
      --non-interactive --agree-tos --no-eff-email
      --email "$CERTBOT_EMAIL"
      --cert-name "$CERT_NAME"
      --deploy-hook "systemctl reload nginx"
  )
  if [[ "$cert_exists" -eq 1 ]]; then
    certbot_args+=(--force-renewal)
  else
    certbot_args+=(--keep-until-expiring)
  fi
  if ! certbot "${certbot_args[@]}"; then
    restore_nginx
    fail "HTTPS 证书申请失败。请检查 ${DOMAIN} 的 DNS 解析和 80 端口后重试"
  fi
fi

cert_ok || fail "证书文件不存在或校验失败：${CERT_FULLCHAIN}"

log "写入 Nginx 站点配置 ${NGINX_AVAILABLE}"
write_ssl_nginx
ln -sfn "$NGINX_AVAILABLE" "$NGINX_ENABLED"
if ! nginx -t; then
  restore_nginx
  fail "Nginx 配置校验失败"
fi
systemctl reload nginx
log "Nginx 已重载"

install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx-study.sh <<'HOOK_EOF'
#!/bin/sh
case " ${RENEWED_DOMAINS:-} " in
  *" __DOMAIN__ "*) systemctl reload nginx ;;
esac
HOOK_EOF
sed -i "s|__DOMAIN__|${DOMAIN}|g" /etc/letsencrypt/renewal-hooks/deploy/reload-nginx-study.sh
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx-study.sh

if ! curl -fsS --max-time 20 "https://${DOMAIN}/api/health" >/dev/null; then
  fail "站点健康检查失败：https://${DOMAIN}/api/health"
fi

printf '\n'
printf '============================================================\n'
printf '站点已部署：https://%s\n' "$DOMAIN"
if [[ "$created_teacher" -eq 1 ]]; then
  printf '老师账号：%s\n' "$created_teacher_username"
  if [[ -n "$generated_password" ]]; then
    printf '初始密码：%s\n' "$generated_password"
  else
    printf '初始密码：你通过 TEACHER_PASSWORD 设置的密码\n'
  fi
  printf '请首次登录后立即修改密码。\n'
else
  printf '老师账号已存在，本次未修改密码。\n'
  printf '如需重置：sudo %s %s/manage.py set-password <username>\n' "$PYTHON_BIN" "$APP_DIR"
fi
printf 'AI 模型：%s\n' "$ai_model"
printf '数据目录：%s\n' "$DATA_DIR"
printf '服务：systemctl status %s\n' "$SERVICE"
printf '日志：journalctl -u %s -f\n' "$SERVICE"
printf '============================================================\n'
