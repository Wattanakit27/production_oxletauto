#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Auto-deploy ของ Content Calendar (production.oxletauto.co.th) — แบบเดียวกับ SaleForce
#   systemd timer เรียกทุก 1 นาที → มีโค้ดใหม่บน GitHub = ดึง (fast-forward เท่านั้น)
#   → pip ถ้า requirements เปลี่ยน → restart → เช็คว่าขึ้น · ไม่มีของใหม่ = ไม่ทำอะไร
# ข้อมูลจริงอยู่ /var/lib/oxlet-calendar (นอกโฟลเดอร์โค้ด) git ไม่แตะ
# ดู log: tail -50 /var/log/oxlet-calendar-autodeploy.log
# ─────────────────────────────────────────────────────────────────────────────

# ขั้นตอนครั้งเดียวบนเซิร์ฟเวอร์ (เช่น ให้สิทธิ์ฐานข้อมูล) ที่ต้องใช้ root: ทำครั้งเดียวต่อชื่อขั้น แล้วจดไว้ใน $STATE
#   สำเร็จ → ไฟล์ <ชื่อ>.done · ไม่สำเร็จ → ไฟล์ <ชื่อ>.failed (ไม่ลองซ้ำเอง ลบไฟล์นี้เพื่อให้ลองใหม่) · ไม่มีผลกับการ deploy
once_steps() {
  local STATE=/var/lib/oxlet-calendar-deploy LOG=/var/log/oxlet-calendar-autodeploy.log name script
  mkdir -p "$STATE" 2>/dev/null || return 0
  for name in grant_cars_v1; do
    script="deploy/${name%_v*}.sh"
    [ -e "$STATE/$name.done" ] || [ -e "$STATE/$name.failed" ] || [ ! -f "$script" ] && continue
    if /bin/bash "$script" >>"$LOG" 2>&1; then
      : >"$STATE/$name.done"; echo "$(date '+%F %T') ขั้นครั้งเดียว $name สำเร็จ" >>"$LOG"
    else
      : >"$STATE/$name.failed"; echo "$(date '+%F %T') ขั้นครั้งเดียว $name ไม่สำเร็จ (ดูข้อความด้านบน · ลบ $STATE/$name.failed เพื่อลองใหม่)" >>"$LOG"
    fi
  done
  return 0
}

# แผนรอบช่องขาย + หัวข้อประจำวัน เดินทางมากับ repo ในโฟลเดอร์ plans/ (เครื่องที่วางแผนจากชีท Monitor เป็นคน push)
#   โฟลเดอร์เปลี่ยนเมื่อไร ให้เว็บนำเข้า (ในนามผู้ใช้ของบริการ) · ไม่แตะแถวที่ทีมแก้แล้ว · ไม่มีผลกับการ deploy
import_plans() {
  local STATE=/var/lib/oxlet-calendar-deploy LOG=/var/log/oxlet-calendar-autodeploy.log APP=/opt/oxlet-calendar ETC=/etc/oxlet-calendar tree
  tree=$(git rev-parse -q --verify HEAD:plans 2>/dev/null) || return 0
  mkdir -p "$STATE" 2>/dev/null || return 0
  [ "$(cat "$STATE/plans.tree" 2>/dev/null)" = "$tree" ] && return 0
  echo "$tree" >"$STATE/plans.tree"
  echo "$(date '+%F %T') นำเข้าแผนจาก plans/ (${tree:0:7})" >>"$LOG"
  sudo -u oxletcal bash -c "set -a; . $ETC/env; set +a; cd $APP/server && OXLET_LEAD_PULL=0 $APP/.venv/bin/python -X utf8 manage.py import-plans $APP/plans" >>"$LOG" 2>&1 \
    || echo "$(date '+%F %T') นำเข้าแผนไม่สำเร็จ (ดูข้อความด้านบน · ลบ $STATE/plans.tree เพื่อลองใหม่)" >>"$LOG"
  return 0
}

main() {
  set -u
  local LOG=/var/log/oxlet-calendar-autodeploy.log DIR=/opt/oxlet-calendar BRANCH=main SVC=oxlet-calendar
  log() { echo "$(date '+%F %T') $*" >>"$LOG"; logger -t oxlet-calendar-autodeploy -- "$*" 2>/dev/null; return 0; }

  cd "$DIR" || { log "ไม่พบ $DIR"; return 1; }
  once_steps
  import_plans
  git fetch -q origin "$BRANCH" 2>>"$LOG" || { log "git fetch ไม่ได้"; return 1; }
  local old new
  old=$(git rev-parse HEAD) && new=$(git rev-parse "origin/$BRANCH") || return 1
  [ "$old" = "$new" ] && return 0
  if ! git merge-base --is-ancestor "$old" "$new"; then
    log "โค้ดบนเซิร์ฟเวอร์มี commit ที่ GitHub ไม่มี — ไม่ deploy"
    return 1
  fi
  log "พบโค้ดใหม่ ${old:0:7} → ${new:0:7} ($(git log -1 --format=%s "$new" | cut -c1-80))"
  git merge -q --ff-only "origin/$BRANCH" >>"$LOG" 2>&1 || { log "ดึงโค้ดไม่ได้ (ดู git status) — ไม่ deploy"; return 1; }
  if git diff --name-only "$old" "$new" | grep -qx 'server/requirements.txt'; then
    "$DIR/.venv/bin/pip" install -q -r server/requirements.txt >>"$LOG" 2>&1 || { log "pip ไม่สำเร็จ — ไม่ restart"; return 1; }
  fi
  # เปลี่ยนแค่ในโฟลเดอร์ plans/ (เช่น รายการรถรอถ่ายรูปที่คอมสำนักงานส่งทุก 30 นาที) = ไม่ต้อง restart · import_plans รอบถัดไปนำเข้าเอง
  if ! git diff --name-only "$old" "$new" | grep -qv '^plans/'; then log "อัปเดตแค่ plans/ ${new:0:7} — ไม่ restart"; return 0; fi
  systemctl restart "$SVC" >>"$LOG" 2>&1 || { log "restart ไม่สำเร็จ"; return 1; }
  sleep 4
  if systemctl is-active --quiet "$SVC"; then log "deploy ${new:0:7} สำเร็จ"; else log "restart แล้ว $SVC ไม่ขึ้น — journalctl -u $SVC -n 50"; return 1; fi
}

main "$@"
