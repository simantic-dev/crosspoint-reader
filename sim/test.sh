#!/bin/sh
# Runs the committed X4 (ESP32-C3) CrossPoint image on the simulator, unpaced: boot -> Home -> FileBrowser ->
# demo.epub -> two page turns (scripted ADC buttons, sim/pages.yaml). Pass = those activities were entered,
# the reader saved page 2, and no fault lines. SD image is built from sim/mkepub.py with mtools.
# In parallel, the X4 Pro (ESP32-S3) image: boot -> Home -> FileBrowser -> demo.epub by scripted GT911 taps,
# one swipe to page 2 (sim/x4pro.yaml). Pass = the SDMMC card mounted, those activities, page 1 saved after
# the swipe, the RTC read, the CW2017 gauge running, the UC8179 probe reading FLG 0x13 as on the real unit,
# no fault or init-failed lines.
# FRAMES=<dir> keeps the X4 Pro panel frames (PGM; sim/frame2png.py, rotate 90 deg clockwise to view).
cd "$(dirname "$0")/.." || exit 1
SIM=${SIM:-sim}
O=$(mktemp -d) || exit 1
trap 'rm -rf "$O"' EXIT
export EPD_DUMP="$O/epd" SD_IMAGE="$O/sd.img"
mkdir "$O/sdc" "$O/pro"
python3 sim/mkepub.py "$O/sdc/demo.epub" || exit 1
printf 'Plain text file on the simulated card.\n' > "$O/sdc/notes.txt"
mformat -C -i "$SD_IMAGE" -T 131072 -F -c 1 :: && mcopy -i "$SD_IMAGE" "$O/sdc/demo.epub" "$O/sdc/notes.txt" :: || exit 1
cp "$SD_IMAGE" "$O/sd-pro.img"
"$SIM" run --scenario sim/pages.yaml --ascii > "$O/uart.log" 2> "$O/sim.log" &
x4=$!
EPD_DUMP="$O/pro/epd" SD_IMAGE="$O/sd-pro.img" "$SIM" run --scenario sim/x4pro.yaml --ascii > "$O/pro-uart.log" 2> "$O/pro-sim.log"
wait $x4
[ -n "$FRAMES" ] && mkdir -p "$FRAMES" && cp "$O"/pro/*.pgm "$FRAMES"/
rc=0
echo "X4 (ESP32-C3)"
for a in "SD card detected" "Entering activity: Home" "Entering activity: FileBrowser" "Entering activity: EpubReader"; do
  if grep -qF "$a" "$O/uart.log"; then echo "ok   $a"; else echo "FAIL $a"; rc=1; fi
done
if grep -qE 'Progress saved: spine=[0-9]+ offset=[0-9]+ page=2' "$O/uart.log"; then echo "ok   page 2 saved"; else echo "FAIL page 2 saved"; rc=1; fi
if grep -qE 'Guru Meditation|panic|abort\(\)|assert failed|Backtrace|HardFault' "$O/uart.log"; then echo "FAIL fault lines"; rc=1; else echo "ok   no faults"; fi
echo "X4 Pro (ESP32-S3)"
for a in "Device: xteink_x4_pro" "SDMMC card mounted" "RTC clock read:" "FLG=13 -> UltraChip" "promoted SSD1677 -> UC8179" \
  "Entering activity: Home" "Entering activity: FileBrowser" "Entering activity: EpubReader"; do
  if grep -qF "$a" "$O/pro-uart.log"; then echo "ok   $a"; else echo "FAIL $a"; rc=1; fi
done
if grep -qF "CW2017 running, SOC" "$O/pro-sim.log"; then echo "ok   CW2017 gauge running"; else echo "FAIL CW2017 gauge running"; rc=1; fi
if grep -qE 'Progress saved: spine=[0-9]+ offset=[0-9]+ page=1' "$O/pro-uart.log"; then echo "ok   page 1 saved after swipe"; else echo "FAIL page 1 saved after swipe"; rc=1; fi
if grep -qE 'RTC not found|SD card initialization failed|Guru Meditation|panic|abort\(\)|assert failed|Backtrace' "$O/pro-uart.log" ||
  grep -q 'callbacks raised' "$O/pro-sim.log"; then echo "FAIL fault or init-failed lines"; rc=1; else echo "ok   no faults"; fi
exit $rc
