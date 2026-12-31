#!/data/data/com.termux/files/usr/bin/bash
# email_monitor_report.sh — tunggu pemantau cron e-mel tamat, kemudian cetak laporannya.
# Dipakai oleh cron one-shot (no_agent) supaya laporan sampai ke Telegram tanpa terminal.
# Guna: email_monitor_report.sh [pid] [fail-laporan]
set -u
PID="${1:-13380}"
FAIL="${2:-/data/data/com.termux/files/usr/tmp/hermes-monitor-email-cron.out.txt}"
HAD=$((20 * 60))
mula=$(date +%s)

# Proses zombie masih lulus `kill -0`; periksa keadaan sebenar dari /proc.
hidup() {
  [ -r "/proc/$PID/stat" ] || return 1
  local st
  st=$(sed 's/.*) //' "/proc/$PID/stat" 2>/dev/null | cut -d' ' -f1)
  [ -n "$st" ] && [ "$st" != "Z" ]
}

lepas_had=0
while hidup; do
  if [ $(( $(date +%s) - mula )) -gt "$HAD" ]; then lepas_had=1; break; fi
  sleep 15
done

echo "📬 LAPORAN PEMANTAU — kerja e-mel (69bb63a520ac)"
echo "================================================"
if [ -f "$FAIL" ]; then
  cat "$FAIL"
else
  echo "⚠️ fail laporan tidak dijumpai: $FAIL"
fi
if [ "$lepas_had" -eq 1 ]; then
  echo
  echo "(nota: pemantau masih berjalan selepas 20 minit — laporan separa)"
fi
