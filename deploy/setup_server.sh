#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# ติดตั้ง Oxlet Content Calendar บน VPS (srv1793506 · เครื่องเดียวกับ SaleForce)
#   รันด้วย root ครั้งเดียว:  bash setup_server.sh     (รันซ้ำได้ ขั้นที่ทำแล้วจะข้าม)
#
#   โค้ด   /opt/oxlet-calendar          (git · root เป็นเจ้าของ · ดึงเองทุก 1 นาที)
#   ข้อมูล /var/lib/oxlet-calendar      (oxlet.sqlite, backups, secret.key · ผู้ใช้ oxletcal)
#   ค่า    /etc/oxlet-calendar/env      (คีย์ร่วมกับ Portal: CONTENT_CAL_SECRET ใน /opt/oxlet/.env)
#          /etc/oxlet-calendar/pg.env   (บัญชี Postgres อ่านอย่างเดียว oxletcal_ro: อ่าน dash_lead_sheet_row ตารางเดียว)
#   เว็บ   127.0.0.1:8010 ← nginx ← https://production.oxletauto.co.th
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

DOMAIN=production.oxletauto.co.th
IP=76.13.214.140
APP=/opt/oxlet-calendar
DATA=/var/lib/oxlet-calendar
ETC=/etc/oxlet-calendar
PORT=8010
SVC_USER=oxletcal
GH_REPO=Wattanakit27/OxletautoMobile
KEY=/root/.ssh/oxlet_calendar_deploy
PORTAL_ENV=/opt/oxlet/.env

say() { printf '\n\033[1;35m== %s\033[0m\n' "$*"; }
[ "$(id -u)" = 0 ] || { echo "ต้องรันด้วย root"; exit 1; }

say "1/9 ผู้ใช้ระบบ $SVC_USER"
id "$SVC_USER" >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin "$SVC_USER"
install -d -o "$SVC_USER" -g "$SVC_USER" -m 750 "$DATA"
install -d -o root -g "$SVC_USER" -m 750 "$ETC"

say "2/9 กุญแจดึงโค้ดจาก GitHub (deploy key อ่านอย่างเดียว)"
install -d -m 700 /root/.ssh
[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C "VPS deploy (oxlet calendar)" -f "$KEY"
if ! grep -q '^Host github-oxlet-calendar$' /root/.ssh/config 2>/dev/null; then
  cat >>/root/.ssh/config <<EOF

Host github-oxlet-calendar
    HostName github.com
    User git
    IdentityFile $KEY
    IdentitiesOnly yes
    HostKeyAlias github.com
    StrictHostKeyChecking accept-new
EOF
  chmod 600 /root/.ssh/config
fi
install -m 644 "$KEY.pub" /tmp/oxlet_calendar_deploy.pub     # ให้ Claude อ่านไปเพิ่มใน GitHub
echo "กุญแจสาธารณะ (เพิ่มเป็น Deploy key ของ $GH_REPO แบบอ่านอย่างเดียว):"
cat "$KEY.pub"

say "3/9 ดึงโค้ด"
REPO="git@github-oxlet-calendar:$GH_REPO.git"
if [ ! -d "$APP/.git" ]; then
  for i in $(seq 1 120); do
    if git ls-remote "$REPO" HEAD >/dev/null 2>&1; then break; fi
    [ "$i" = 1 ] && echo "รอเพิ่มกุญแจใน GitHub (เช็คทุก 10 วินาที สูงสุด 20 นาที)..."
    sleep 10
  done
  git clone -q "$REPO" "$APP"
fi
git -C "$APP" log -1 --format='โค้ด %h %s'

say "4/9 Python venv + ไลบรารี"
[ -x "$APP/.venv/bin/python" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip >/dev/null
"$APP/.venv/bin/pip" install -q -r "$APP/server/requirements.txt"

say "5/9 คีย์ร่วมกับ Portal"
SECRET=""
[ -f "$ETC/env" ] && SECRET=$(grep -m1 '^OXLET_PORTAL_SECRET=' "$ETC/env" | cut -d= -f2- || true)
[ -z "$SECRET" ] && SECRET=$(grep -m1 '^CONTENT_CAL_SECRET=' "$PORTAL_ENV" 2>/dev/null | cut -d= -f2- || true)
[ -z "$SECRET" ] && SECRET=$(openssl rand -hex 32)
umask 027
cat >"$ETC/env" <<EOF
OXLET_HOST=127.0.0.1
OXLET_PORT=$PORT
OXLET_PROXY=1
OXLET_HTTPS=1
OXLET_DATA=$DATA
OXLET_PG_ENV=$ETC/pg.env
OXLET_PORTAL_URL=https://portal.oxletauto.co.th
OXLET_PORTAL_SECRET=$SECRET
EOF
chown root:"$SVC_USER" "$ETC/env"; chmod 640 "$ETC/env"
if ! grep -q '^CONTENT_CAL_SECRET=' "$PORTAL_ENV"; then
  printf '\n# Content Calendar (https://%s) — คีย์ตัวเดียวกับ %s/env\nCONTENT_CAL_SECRET=%s\nCONTENT_CAL_URL=https://%s\nCONTENT_CAL_API=http://127.0.0.1:%s\n' \
    "$DOMAIN" "$ETC" "$SECRET" "$DOMAIN" "$PORT" >>"$PORTAL_ENV"
  echo "เพิ่มคีย์ใน $PORTAL_ENV แล้ว (Portal อ่านตอน restart รอบ deploy ถัดไป)"
fi
umask 022

say "6/9 บัญชี Postgres อ่านอย่างเดียวสำหรับดึง Lead"
if [ ! -s "$ETC/pg.env" ]; then
  PGPW=$(openssl rand -hex 24)
  if sudo -u postgres psql -d oxlet -tAc "select 1 from pg_roles where rolname='oxletcal_ro'" | grep -q 1; then
    sudo -u postgres psql -d oxlet -v ON_ERROR_STOP=1 -v pw="$PGPW" -q <<'SQL'
ALTER ROLE oxletcal_ro PASSWORD :'pw';
SQL
  else
    sudo -u postgres psql -d oxlet -v ON_ERROR_STOP=1 -v pw="$PGPW" -q <<'SQL'
CREATE ROLE oxletcal_ro LOGIN PASSWORD :'pw';
SQL
  fi
  sudo -u postgres psql -d oxlet -v ON_ERROR_STOP=1 -q <<'SQL'
GRANT CONNECT ON DATABASE oxlet TO oxletcal_ro;
GRANT USAGE ON SCHEMA public TO oxletcal_ro;
GRANT SELECT ON public.dash_lead_sheet_row TO oxletcal_ro;
ALTER ROLE oxletcal_ro SET default_transaction_read_only = on;
SQL
  umask 027
  printf 'PGHOST=127.0.0.1\nPGPORT=5432\nPGDATABASE=oxlet\nPGUSER=oxletcal_ro\nPGPASSWORD=%s\n' "$PGPW" >"$ETC/pg.env"
  umask 022
  chown root:"$SVC_USER" "$ETC/pg.env"; chmod 640 "$ETC/pg.env"
fi

# ข้อมูลรถสำหรับตัวช่วย Hook: ให้ผ่านฟังก์ชัน oxletcal_cars() เท่านั้น (ดู deploy/grant_cars.sh)
bash "$APP/deploy/grant_cars.sh" || echo "ให้สิทธิ์อ่านข้อมูลรถไม่สำเร็จ (ตัวช่วย Hook จะใช้ได้แค่สูตรสำเร็จ)"

say "7/9 นำเข้าข้อมูล (ครั้งแรกเท่านั้น)"
run_as_app() { sudo -u "$SVC_USER" bash -c "set -a; . $ETC/env; set +a; cd $APP/server && $APP/.venv/bin/python $*"; }
if [ ! -f "$DATA/oxlet.sqlite" ]; then
  OXLET_LEAD_PULL=0 run_as_app "manage.py import $APP/server/data/claude-export"
else
  echo "มีฐานข้อมูลแล้ว ข้าม"
fi

say "8/9 บริการ systemd + ดึงโค้ดเองทุก 1 นาที"
cat >/etc/systemd/system/oxlet-calendar.service <<EOF
[Unit]
Description=Oxlet Content Calendar (production.oxletauto.co.th)
After=network.target postgresql.service

[Service]
User=$SVC_USER
Group=$SVC_USER
WorkingDirectory=$APP/server
EnvironmentFile=$ETC/env
ExecStart=$APP/.venv/bin/python app.py
Restart=always
RestartSec=3
# กันไม่ให้แย่ง RAM จาก SaleForce (เว็บนี้ใช้จริงราว 60-100 MB)
MemoryMax=400M

[Install]
WantedBy=multi-user.target
EOF
cat >/etc/systemd/system/oxlet-calendar-autodeploy.service <<EOF
[Unit]
Description=Oxlet Content Calendar auto-deploy (ดึงโค้ดใหม่จาก GitHub → restart)
After=network-online.target

[Service]
Type=oneshot
Environment=HOME=/root
ExecStart=/bin/bash -c 'exec 9>/run/oxlet-calendar-autodeploy.lock; flock -n 9 || exit 0; exec /bin/bash $APP/deploy/autodeploy.sh'
TimeoutStartSec=900
EOF
cat >/etc/systemd/system/oxlet-calendar-autodeploy.timer <<'EOF'
[Unit]
Description=เช็คโค้ด Content Calendar ใหม่บน GitHub ทุก 1 นาที

[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable -q --now oxlet-calendar.service oxlet-calendar-autodeploy.timer
systemctl restart oxlet-calendar.service
sleep 3
systemctl is-active --quiet oxlet-calendar && echo "บริการ oxlet-calendar ขึ้นแล้ว" || { journalctl -u oxlet-calendar -n 30 --no-pager; exit 1; }
curl -s -o /dev/null -w "ตอบที่ 127.0.0.1:$PORT → %{http_code}\n" "http://127.0.0.1:$PORT/login" || true
run_as_app "manage.py pull-lead" || echo "ดึง Lead ครั้งแรกไม่สำเร็จ (ดู $DATA/server.log)"

say "9/9 nginx + HTTPS"
cat >/etc/nginx/sites-available/oxlet-calendar <<EOF
# Content Calendar ทีมคอนเทนต์ — app ที่ 127.0.0.1:$PORT (/opt/oxlet-calendar · setup_server.sh)
# ฟังเฉพาะ IPv4 เหมือน block อื่นในเครื่องนี้ (ดูหมายเหตุใน sites-available/n8n)
server {
    listen 80;
    server_name $DOMAIN;
    client_max_body_size 8M;
    location / {
        proxy_pass http://127.0.0.1:$PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
EOF
ln -sf /etc/nginx/sites-available/oxlet-calendar /etc/nginx/sites-enabled/oxlet-calendar
nginx -t && systemctl reload nginx
RES=$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}' || true)
if [ "$RES" = "$IP" ]; then
  if [ ! -d "/etc/letsencrypt/live/$DOMAIN" ]; then
    certbot --nginx -d "$DOMAIN" --non-interactive --redirect || echo "ออก HTTPS ไม่สำเร็จ ลองใหม่: certbot --nginx -d $DOMAIN --redirect"
  fi
  curl -s -o /dev/null -w "https://$DOMAIN/login → %{http_code}\n" "https://$DOMAIN/login" || true
else
  echo "DNS ของ $DOMAIN ยังไม่ชี้มาเครื่องนี้ (ได้ '${RES:-ไม่มี}') — เพิ่มระเบียน A แล้วรอสักครู่ จากนั้นรันสคริปต์นี้อีกครั้ง หรือ:"
  echo "  certbot --nginx -d $DOMAIN --redirect"
fi

say "เสร็จ"
echo "log deploy: /var/log/oxlet-calendar-autodeploy.log · log เว็บ: $DATA/server.log · journalctl -u oxlet-calendar"
