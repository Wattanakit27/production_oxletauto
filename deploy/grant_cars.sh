#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# ให้ Content Calendar อ่าน "ข้อมูลรถ" ได้ (สำหรับตัวช่วย Hook แบบ สูตร + ข้อมูลรถ) · รันด้วย root · รันซ้ำได้
#
#   สร้างฟังก์ชัน public.oxletcal_cars() ในฐานข้อมูล oxlet แล้วให้บัญชีอ่านอย่างเดียว oxletcal_ro เรียกได้
#   ฟังก์ชันคืนเฉพาะ: ทะเบียน ยี่ห้อ รุ่น ปี สี ไมล์ สถานะ วันที่เข้ามา ชื่อรุ่นเต็ม ราคา ราคาก่อนปรับ
#   ไม่คืน extra->detail และ extra->owner (มีชื่อเจ้าของรถ) และ oxletcal_ro ยังอ่านตาราง cars_car ตรง ๆ ไม่ได้
#
#   ใช้ฟังก์ชัน (ไม่ใช่ view) เพราะตัวฟังก์ชันเก็บเป็นข้อความ จึงไม่ผูกกับคอลัมน์ของ cars_car
#   → Portal แก้โครงสร้างตารางได้ตามปกติ ไม่มีอะไรขวาง (ถ้าคอลัมน์ที่ใช้ถูกลบ ฟังก์ชันจะ error ตอนเรียกเท่านั้น)
#
#   แล้วเปิด OXLET_PLAN_SCRIPTS=1 ใน /etc/oxlet-calendar/env และ restart บริการ
#   ยกเลิก: sudo -u postgres psql -d oxlet -c "DROP FUNCTION public.oxletcal_cars()"  แล้วลบบรรทัด OXLET_PLAN_SCRIPTS
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "ต้องรันด้วย root"; exit 1; }
ETC=/etc/oxlet-calendar
SVC=oxlet-calendar

sudo -u postgres psql -d oxlet -v ON_ERROR_STOP=1 -q <<'SQL'
CREATE OR REPLACE FUNCTION public.oxletcal_cars()
RETURNS TABLE(plate text, brand text, model text, year integer, color text, km integer, stage text, status text,
              date_in date, name text, price_num text, price_was text, price_was_at text, updated_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $fn$
  SELECT c.plate::text, c.brand::text, c.model::text, c.year::integer, c.color::text, c.km::integer, c.stage::text, c.status::text,
         c.date_in::date, c.extra->>'name', c.extra->>'price_num', c.extra->'price_was'->>'price', c.extra->'price_was'->>'at', c.updated_at
  FROM public.cars_car c
  WHERE c.deleted_at IS NULL AND coalesce(c.plate, '') <> ''
$fn$;
REVOKE ALL ON FUNCTION public.oxletcal_cars() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.oxletcal_cars() TO oxletcal_ro;
SQL

n=$(sudo -u postgres psql -d oxlet -qtAc "SET ROLE oxletcal_ro; SELECT count(*) FROM public.oxletcal_cars()" | tail -1)
echo "oxletcal_ro อ่านข้อมูลรถผ่าน oxletcal_cars() ได้ $n คัน"

if [ -f "$ETC/env" ] && ! grep -q '^OXLET_PLAN_SCRIPTS=' "$ETC/env"; then
  printf 'OXLET_PLAN_SCRIPTS=1\n' >>"$ETC/env"
  echo "เปิด OXLET_PLAN_SCRIPTS=1 ใน $ETC/env"
  systemctl restart "$SVC"
fi
