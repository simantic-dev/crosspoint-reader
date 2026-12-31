#!/bin/sh
# Runs the committed CrossPoint images on the simulator, unpaced, two sims at a time:
# - X4 (ESP32-C3): boot -> Home -> FileBrowser -> demo.epub -> two page turns (scripted ADC buttons, sim/pages.yaml).
#   Pass = those activities were entered, the reader saved page 2, and no fault lines.
# - X3 (ESP32-C3, the X4's image): the firmware finds the three I2C parts and calls the board an X3, then the X4
#   walk on the 792x528 panel, one page by a side button and one by a front button. Pass = X3, UC8253, SD, RTC, IMU,
#   gauge, those activities, page 2 saved, no panel peer warnings.
# - X4 Pro (ESP32-S3): boot -> Home -> FileBrowser -> demo.epub by scripted GT911 taps, one swipe to page 2
#   (sim/x4pro.yaml). Pass = the SDMMC card mounted, those activities, page 1 saved after the swipe, the RTC read,
#   the CW2017 gauge running, the UC8179 probe reading FLG 0x13 as on the real unit, no fault or init-failed lines.
# - X4 Classic, Waveshare ESP32-S3-ePaper-3.97, Metalio E-Ink 4, M5Stack Paper Mono, Seeed Sticky (ESP32-S3):
#   boot -> Home -> FileBrowser -> demo.epub (buttons or touch taps) -> page 2 by the board's own page key
#   (sim/<board>.yaml, sim/<board>.board). Pass = the board name, SD mounted, those activities, page 1 saved after
#   the key, the RTC found and read, the IMU initialized, the gauge/PMIC read by the firmware (its battery level
#   on the I2C trace), no fault or not-found lines.
# - Onyx Picco (ESP32-S3): boot -> Home -> tap Browse Files -> tap demo.epub -> DOWN key to page 2 (sim/picco.yaml).
#   Pass = as above, plus the panel ID read, the TMA525C's capability query, the frontlight driver set up and the
#   charger status read. The battery is an ADC pin, not a gauge: its percentage shows only in the frames.
# - EEGO Reader A4 (ESP32-S3): boot -> Home -> FileBrowser -> demo.epub by scripted GSLX680 taps, DOWN key to
#   page 2 (sim/eego_a4.yaml). Pass = as the boards above, without an IMU (it has none: the firmware's own "SDK IMU
#   not found" is expected), the frontlight and the CW2015 gauge found.
# - Features (sim/checks/): deep sleep and wake back into the same page on the X4 and X4 Pro, page turns by a paired
#   Bluetooth keyboard, and a book uploaded over Wi-Fi through the reader's own web server, then opened.
# - Screens (sim/checks/screens.py): a scripted user opens every screen the firmware has, on the X4 Classic and X4 Pro.
# SD images are built from sim/mkepub.py with mtools. FRAMES=<dir> keeps the S3 boards' panel frames in
# <dir>/<board>/ (PGM; sim/frame2png.py: --transpose for the SSD1677 boards, rotate 90 deg clockwise for the
# UC8179 ones, x4pro and x4c, and the UC8279C one, eego_a4).
cd "$(dirname "$0")/.." || exit 1
SIM=${SIM:-sim}
O=$(mktemp -d) || exit 1
trap 'rm -rf "$O"' EXIT
mkdir "$O/sdc"
python3 sim/mkepub.py "$O/sdc/demo.epub" || exit 1
printf 'Plain text file on the simulated card.\n' > "$O/sdc/notes.txt"
mformat -C -i "$O/sd.img" -T 131072 -F -c 1 :: && mcopy -i "$O/sd.img" "$O/sdc/demo.epub" "$O/sdc/notes.txt" :: || exit 1

run() { # <scenario> <board>: one run, with its own copy of the card, logs and frames under $O/<board>
  mkdir "$O/$2" && cp "$O/sd.img" "$O/$2/sd.img"
  EPD_DUMP="$O/$2/epd" SD_IMAGE="$O/$2/sd.img" "$SIM" run --scenario "sim/$1.yaml" --ascii \
    --frames "$O/$2/i2c.frames" --frames-only i2c > "$O/$2/uart.log" 2> "$O/$2/sim.log"
}
feature() { # <case in sim/checks/cases.py>
  SIM="$SIM" python3 sim/checks/run.py "$1" "$O/$1" > "$O/$1.out" 2>&1 || cat "$O/$1.out"
}
# Three workers: at most three sims at once.
(run pages x4; run x3 x3; run x4pro x4pro; run ws397 ws397; run x4c x4c; run eego_a4 eego_a4) &
a=$!
(run papermono papermono; run metalio_eink4 metalio_eink4; run sticky sticky; run picco picco; feature wake-x4) &
b=$!
feature wifi; feature bluetooth; feature wake-x4pro
wait $a $b
JOBS=3 SIM="$SIM" python3 sim/checks/screens.py -o "$O/screens" > "$O/screens.out" 2>&1
screens=$?
if [ -n "$FRAMES" ]; then
  for b in x4pro x4c ws397 metalio_eink4 papermono sticky picco eego_a4; do mkdir -p "$FRAMES/$b" && cp "$O/$b"/*.pgm "$FRAMES/$b/"; done
  cp -r "$O/screens" "$FRAMES/"
fi

rc=0
check() { # <label> <shell test>
  if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; rc=1; fi
}
has() { # <board> <fixed string in its UART log>
  grep -qF "$2" "$O/$1/uart.log"
}
battery() { # <board> <register write> <read reply>: the firmware read the gauge/PMIC and got the scripted level
  grep -A1 "Wr addr=$2\$" "$O/$1/i2c.frames" | grep -qF "Rd addr=$3"
}
s3() { # <board> <Device name> <SD line> [no-imu]: what every S3 board walkthrough shows
  for a in "Device: $2" "$3" "SDK RTC found" "RTC clock read:" \
    "Entering activity: Home" "Entering activity: FileBrowser" "Entering activity: EpubReader"; do
    check "$a" "has $1 '$a'"
  done
  imu='|IMU not found'
  if [ "$4" = no-imu ]; then imu=; else
    check "IMU initialized" "has $1 'SDK IMU initialized' || has $1 'IMU has no gyroscope'"
  fi
  check "page 1 saved after the page key" "grep -qE 'Progress saved: spine=[0-9]+ offset=[0-9]+ page=1' '$O/$1/uart.log'"
  check "no fault or not-found lines" "! grep -qE 'RTC not found$imu|SD card initialization failed|Guru Meditation|panic|abort\(\)|assert failed|Backtrace' '$O/$1/uart.log' &&
    ! grep -q 'callbacks raised' '$O/$1/sim.log'"
}

echo "X4 (ESP32-C3)"
for a in "SD card detected" "Entering activity: Home" "Entering activity: FileBrowser" "Entering activity: EpubReader"; do
  check "$a" "has x4 '$a'"
done
check "page 2 saved" "grep -qE 'Progress saved: spine=[0-9]+ offset=[0-9]+ page=2' '$O/x4/uart.log'"
check "no faults" "! grep -qE 'Guru Meditation|panic|abort\(\)|assert failed|Backtrace|HardFault' '$O/x4/uart.log'"

echo "X3 (ESP32-C3, same image as the X4)"
for a in "Hardware detect: X3" "VER=FF 09 FF" "SD card detected" "SDK RTC found" "RTC clock read:" "SDK IMU initialized" \
  "Entering activity: Home" "Entering activity: FileBrowser" "Entering activity: EpubReader"; do
  check "$a" "has x3 '$a'"
done
check "page 2 saved" "grep -qE 'Progress saved: spine=[0-9]+ offset=[0-9]+ page=2' '$O/x3/uart.log'"
check "BQ27220 charge level read (78%)" "battery x3 '0x55 len=1 data=2C' '0x55 len=2 data=4E 00'"
check "no fault, not-found or panel peer lines" "! grep -qE 'RTC not found|IMU not found|SD card (not detected|initialization failed)|Guru Meditation|panic|abort\(\)|assert failed|Backtrace' '$O/x3/uart.log' &&
  ! grep -qE 'uc8253:|callbacks raised' '$O/x3/sim.log'"

echo "X4 Pro (ESP32-S3)"
for a in "Device: xteink_x4_pro" "SDMMC card mounted" "RTC clock read:" "FLG=13 -> UltraChip" "promoted SSD1677 -> UC8179" \
  "Entering activity: Home" "Entering activity: FileBrowser" "Entering activity: EpubReader"; do
  check "$a" "has x4pro '$a'"
done
check "CW2017 gauge running" "grep -qF 'CW2017 running, SOC' '$O/x4pro/sim.log'"
check "page 1 saved after swipe" "grep -qE 'Progress saved: spine=[0-9]+ offset=[0-9]+ page=1' '$O/x4pro/uart.log'"
check "no fault or init-failed lines" "! grep -qE 'RTC not found|SD card initialization failed|Guru Meditation|panic|abort\(\)|assert failed|Backtrace' '$O/x4pro/uart.log' &&
  ! grep -q 'callbacks raised' '$O/x4pro/sim.log'"

# Below: the board's own page key turns the page. Navigation is by buttons (X4 Classic, Waveshare) or touch taps
# (Metalio, Paper Mono, Sticky). Paper Mono and Sticky need the touch INT/RST/power lines to reach scripted I2C
# peers on the S3 (pyrite#7234, merged 2026-12-21); on sim 0.11.7 their taps are not seen and they stop at Home.
echo "X4 Classic (ESP32-S3, buttons)"
s3 x4c xteink_x4_classic "SDMMC card mounted"
check "X4C: VER probe id=01 -> UC8179" "has x4c 'X4C: VER probe id=01 -> UC8179'"
check "CW2017 gauge running" "grep -qF 'CW2017 running, SOC' '$O/x4c/sim.log'"

echo "Waveshare ESP32-S3-ePaper-3.97 (buttons)"
s3 ws397 ws397 "SDMMC card mounted"
check "AXP2101 ALDO3 (panel rail) on" "grep -qF 'AXP2101: ALDO3 on' '$O/ws397/sim.log'"
check "AXP2101 battery 72 % read" "battery ws397 '0x34 len=1 data=A4' '0x34 len=1 data=48'"

echo "Metalio E-Ink 4 (CST816S taps, NEXT cover key)"
s3 metalio_eink4 metalio_eink4 "SDMMC card mounted"
check "BQ27220 battery 66 % read" "battery metalio_eink4 '0x55 len=1 data=2C' '0x55 len=2 data=42 00'"

echo "M5Stack Paper Mono (FT6336U taps, DOWN key)"
s3 papermono m5stack_paper_mono "SDMMC card mounted"
check "M5PM1 battery 3950 mV read" "battery papermono '0x6E len=1 data=20' '0x6E len=8 data=E4 0C 6E 0F'"

echo "Seeed Sticky (GT911 taps, DOWN key, SD on the panel's SPI bus)"
s3 sticky sticky "SD card detected"
check "CMD 0x70 probe picks SSD1677" "has sticky 'BUSY idle low: SSD1677'"
check "BQ27220 battery 66 % read" "battery sticky '0x55 len=1 data=2C' '0x55 len=2 data=42 00'"

echo "Onyx Picco (TMA525C taps, DOWN key)"
s3 picco picco "SDMMC card mounted"
check "panel ID read" "has picco 'Picco panel DEPG0397'"
check "TMA525C touch found" "has picco 'Picco touch reports up to 2 contacts'"
check "frontlight driver found" "has picco 'Frontlight up:' && ! has picco 'Picco frontlight'"
check "SGM41562 charger status read" "battery picco '0x03 len=1 data=08' '0x03 len=1 data=00'"

echo "EEGO Reader A4 (GSLX680 taps, DOWN key, SD on its own SPI bus)"
s3 eego_a4 eego_a4 "SD card detected" no-imu
check "UC8279C panel refreshed" "has eego_a4 'A4 refresh'"
check "GSLX680 firmware running" "grep -qF 'GSLX680 firmware running' '$O/eego_a4/sim.log'"
check "frontlight found" "has eego_a4 'Frontlight up'"
check "CW2015 battery 3.9 V, 64 % read" "battery eego_a4 '0x62 len=1 data=02' '0x62 len=7 data=31 F3 40 00'"

for b in wake-x4 wake-x4pro; do
  echo "Sleep and wake ($b)"
  check "power button enters deep sleep" "has $b 'Entering deep sleep'"
  check "wakes from deep sleep into the reader" "sed -n '/rst:0x5 (DSLEEP)/,\$p' '$O/$b/uart.log' | grep -qF 'Entering activity: EpubReader'"
  check "still on page 2 after the wake" "sed -n '/rst:0x5 (DSLEEP)/,\$p' '$O/$b/uart.log' | grep -qE 'Progress saved: spine=0 offset=[0-9]+ page=2'"
done

echo "Bluetooth keyboard (X4)"
check "paired, link encrypted" "grep -qF 'link encrypted' '$O/bluetooth/sim.log'"
check "every key press after the reader reconnects turns a page" "presses=\$(awk '/report notifications on/ {n=0} /PRESS/ {n++} END {print n}' '$O/bluetooth/sim.log'); [ \$presses -ge 10 ] && [ \$(grep -c 'key 0x4F .* -> next' '$O/bluetooth/uart.log') -eq \$presses ]"
check "the keyboard turned to page 4" "grep -qE 'Progress saved: spine=0 offset=[0-9]+ page=4' '$O/bluetooth/uart.log'"

echo "Wi-Fi book transfer (X4)"
check "book uploaded, on the card and downloaded again, three equal hashes" "[ \$(grep -cE '^[0-9a-f]{64} ' '$O/wifi/transfer.log') -eq 3 ] && [ \$(grep -oE '^[0-9a-f]{64}' '$O/wifi/transfer.log' | sort -u | wc -l) -eq 1 ]"
check "book list and reader opened after the transfer" "sed -n '/Web server started/,\$p' '$O/wifi/uart.log' | grep -qF 'Entering activity: EpubReader'"

echo "All feature runs"
check "no faults" "! grep -lE 'Guru Meditation|panic|abort\(\)|assert failed|Backtrace' '$O/wake-x4/uart.log' '$O/wake-x4pro/uart.log' '$O/bluetooth/uart.log' '$O/wifi/uart.log'"

echo "Every screen (X4 Classic, X4 Pro)"
cat "$O/screens.out"
check "every walk finished and every screen opened" "[ $screens -eq 0 ]"
exit $rc
