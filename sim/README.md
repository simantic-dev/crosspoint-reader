## This fork: CrossPoint running in a simulator

Simantic's fork of CrossPoint, kept as a simulation showcase. The `sim/` directory runs the real firmware
(`default` env, ESP32-C3, Xteink X4/X3 binary) on a simulated ESP32-C3 with a simulated microSD card and a simulated
SSD1677 e-paper panel, and drives the front buttons. Nothing here is offered back or posted upstream. The firmware
sources are unchanged; there are no firmware edits.

**Status: boots, finds the SD card, shows the home screen and the file browser, opens an EPUB and turns pages
with the simulated buttons.** Every image below is a real panel frame from the run (dumped from the panel peer's BW
RAM at each display refresh), not a mock-up.

| Home | File browser | Reader, page 1 | Page 2 | Page 3 |
| --- | --- | --- | --- | --- |
| ![](sim/screenshots/02-home.png) | ![](sim/screenshots/03-file-browser.png) | ![](sim/screenshots/04-reader-page1.png) | ![](sim/screenshots/05-reader-page2.png) | ![](sim/screenshots/06-reader-page3.png) |

An animated walkthrough of the same five frames is [sim/screenshots/walkthrough.gif](sim/screenshots/walkthrough.gif).
Before this work the fork showed one frame, the "SD card error" screen
([sim/screenshots/01-sd-card-error-before.png](sim/screenshots/01-sd-card-error-before.png)).

Scenario behind the walkthrough (`sim/x4.board`, from the board file, `sim/peers/*.py` and `sim/drive.py`):

```mermaid
flowchart LR
  x4["X4 firmware on simulated ESP32-C3<br/>(CrossPoint default env, unmodified)"]
  flash(["flash<br/>SPI.Micron_MT25Q"])
  x4 -- "SPI1" --- flash
  bus(["x4_spi.py peer on SPI2<br/>splits bytes by chip select"])
  x4 -- "SPI2: SCLK 8, MOSI 10, MISO 7" --- bus
  sd(["microSD card<br/>sd_spi.py, FAT image: demo.epub, notes.txt"])
  epd(["SSD1677 e-paper panel<br/>ssd1677.py, 800x480 BW RAM"])
  bus -- "CS GPIO12: SD sectors" --- sd
  bus -- "CS GPIO21 + DC GPIO4: frames, BUSY GPIO6" --- epd
  pwr(["power button<br/>pin_script.py, GPIO3 low 1.5 s"])
  x4 -- "GPIO3" --- pwr
  ctl(["drive.py<br/>front buttons: ADC GPIO1/GPIO2 via control port"])
  ctl -. "volts on ch1/ch2" .-> x4
```

```sh
sim/build.sh        # PlatformIO build of the unmodified default env
sim/run.sh          # ~40 s wall: boots, presses buttons, converts frames to PNG in sim/out/, checks activities
sim/live.sh         # interactive: opens sim/reader.html, the panel and the buttons live over the control port
sim pages           # `sim run --scenario sim/pages.yaml`: opens demo.epub and turns two pages in virtual time
```

**Live reader** (`sim/live.sh`, `sim/reader.html`): the panel as shown and the front and power buttons, in the
browser. Arrow keys turn pages, Enter is OK, Esc is Back. The page is the panel's BW plane at its last plain
refresh. A refresh after a custom waveform (0x32) is CrossPoint's grayscale pass; its grey levels are in the PGM
frame dumps, not in the live page. `sim/pages.yaml` presses the same buttons as scripted ADC
voltages in virtual time, so it does not depend on host load the way `run.sh`'s wall-clock presses do.

**`sim/test.sh`** is the nightly check: ten boards (X4, X3, X4 Pro, X4 Classic, Waveshare 3.97, Metalio E-Ink 4,
Paper Mono, Sticky, Picco, EEGO A4) boot, open a book and turn pages, then `sim/checks/` puts the X4 and X4 Pro to deep sleep and wakes
them, turns pages from a Bluetooth keyboard, and sends a book over Wi-Fi. It needs `sim` 0.12.1 or later, python3, curl
and mtools. `python3 sim/checks/run.py wifi out` runs one feature and keeps its logs and pictures.

**`python3 sim/checks/screens.py -o out`** (part of `sim/test.sh`) opens every screen the firmware has. A scripted user
(`sim/peers/robot.py`) presses keys, waits for the firmware's own `Entering activity:` log line and keeps a picture of each
screen; the walks are in `sim/checks/screen_routes.py`. It fails when a walk stops, the firmware crashes, a screen of the
list was not opened, or a new screen is not in the list. One walk: `python3 sim/checks/screens.py reader -o out`.

**`sim/latest.sh`** replaces the committed images with CrossPoint's newest `develop` CI build, or with any CI run, e.g. a
pull request's: `sim/latest.sh RUN_ID && sim/test.sh`. `sim/firmware.version` names the build committed here.

**Xteink X3 (ESP32-C3)**: the same `default` image, on `sim/x3.board` (BoardConfig.h `XTEINK_X3`). `sim/x3.yaml`
boots it, opens demo.epub and turns one page with a side button and one with a front button; `sim/test.sh` checks it.
The firmware calls the board an X3 by itself, from the three I2C parts it finds (BQ27220 gauge, DS3231 clock, QMI8658
motion sensor), and reads the panel ID (`sim/peers/uc8253.py`, 792x528; `sim/peers/x3_spi.py` is the shared SPI2 bus).
Panel frames are dumped in the 792x528 glass orientation; rotate them 90 degrees clockwise to read the portrait page.
- The panel's grey levels and refresh time are a model, as on the X4.
- `"variant": "uc8279"` models the later units' controller. Its black-and-white pages show; its grey waveforms are
  not modelled, so no text anti-aliasing.

**X4 Pro (ESP32-S3)**: `sim/x4pro.factory.bin` is the `x4pro` build named in `sim/firmware.version`. `sim/x4pro.yaml`
boots it on `sim/x4pro.board` (BoardConfig.h `XTEINK_X4_PRO`):
- UC8179 panel on SPI2
- microSD on SDMMC
- GT911 touch at 0x5D
- BM8563 RTC at 0x51
- CW2017 gauge at 0x63

Scripted GT911 touches tap Browse Files, tap demo.epub, then swipe to page 2. `sim/test.sh` runs it beside the X4
check (about 11 s simulated). Panel frames are the 800x480 glass; rotate them 90 degrees clockwise to read the
portrait page. Workarounds on current `sim`:
- The card is a script (`sim/peers/sd_card.py`), because `SD.SDCard @ sdmmc` ignores `imageFile` on ESP32-S3
  (simantic-dev/pyrite#7038).
- The GT911 uses `"pins": false` (powered, out of reset, at 0x5D), because I2C peers get no pad arrows on the S3 yet
  (simantic-dev/pyrite#7035). With that fix (draft pyrite#7234), drop `"pins": false` and the same walkthrough
  passes on real RST/INT/power pins.
- Grey levels: a refresh with register LUTs (CrossPoint's one-pass text anti-aliasing) runs the loaded waveform
  per pixel ({NEW, OLD} bits, CDI DDX table) and dumps 8-bit levels. The ink response (18 frames for a full swing,
  linear, clamped) is a modelled simplification, not measured on the glass.

**More ESP32-S3 boards**: `sim/<board>.factory.bin` is `pio run -e <board>` at commit 1ecda606, booted by
`sim/<board>.yaml` on `sim/<board>.board` (pins and addresses from the BoardConfig.h profile named in each board file).
Each one boots, opens demo.epub and turns to page 2 with the board's own page key; `sim/test.sh` checks them.

| Board (env) | Panel | SD | Navigation, page key | RTC, IMU, battery |
| --- | --- | --- | --- | --- |
| Xteink X4 Classic (`x4c`) | UC8179 (VER probe id 01) | SDMMC 1-bit | buttons OK, DOWN GPIO7 | BM8563, QMI8658, CW2017 |
| Waveshare ESP32-S3-ePaper-3.97 (`ws397`) | SSD1677, rail = AXP2101 ALDO3 | SDMMC 4-bit | buttons OK, DOWN GPIO6 | PCF85063, QMI8658, AXP2101 |
| Metalio E-Ink 4 (`metalio_eink4`) | SSD1677 | SDMMC 1-bit | CST816S taps, NEXT cover key | PCF8563, SC7A20H, BQ27220 |
| M5Stack Paper Mono (`papermono`) | SSD1677, ROTATE_180 profile | SDMMC 4-bit | FT6336U taps, DOWN GPIO3 | RX8130CE, BMI270, M5PM1 |
| Seeed Sticky (`sticky`) | SSD1677 (CMD 0x70 probe) | SPI, shares the panel bus | GT911 taps, DOWN GPIO6 | PCF8563, LSM6DS3, BQ27220 |

- The X4 Classic reads the panel ID and, with no answer and no NVS `hw_calib/screenType`, assumes a UC8279, so the
  board file carries the UC8179 variant; an SSD1677 X4C is only picked by a stock-written screenType.
- The SSD1677 peer models data entry X decrement (a byte's MSB lands on the highest of its 8 pixels) and the 0x01
  TB gate-scan flip, which the Paper Mono's 180-degree profile uses, and drives BUSY low from power-on (the Sticky
  tells SSD1677 from SSD2677 by BUSY's idle level).
- Paper Mono and Sticky taps need pyrite#7234 (touch INT/RST/power lines on the S3).
- SSD1677 frames read as held with `sim/frame2png.py --transpose`.

**Onyx Picco / BOOX Tiles** (`picco`, develop 82ff6e63, `sim/picco.board`): boots, mounts the card, opens demo.epub by
touch and turns the page with the DOWN key. Simplified: the panel ID a real unit returns is not documented, so the
board file answers one the driver reads as DEPG0397; the TMA525C (`sim/peers/tma525c.py`) is built from the driver
source, one finger, application mode only; the newer units' FT6336U touch and AW32001 charger are not modelled; the
charger and frontlight are plain registers. The panel peer's linear ink model leaves a faint ghost of the boot logo on
Home. Frames read upright with `sim/frame2png.py --transpose`.

**EEGO Reader A4 (ESP32-S3)**: `sim/eego_a4.factory.bin` is the `eego_a4` build named in `sim/firmware.version`,
booted by `sim/eego_a4.yaml` on `sim/eego_a4.board` (BoardConfig.h `EEGO_A4`, whose pins the SDK says are not
hardware-confirmed). Simplified: the UC8279C peer's LUT group layout, frame time and ink response are read off the
driver's tables and comments, not a datasheet; the GSLX680 peer takes the firmware upload without running it, and
is driven with raw digitizer values; the CW2015 (fixed 3.9 V, 64 %) and the LM3630A are plain register files; the
SD power switch and the charger status pin are not modelled. The board has no IMU, so the firmware logs
`SDK IMU not found`. Rotate its 768x552 frames 90 degrees clockwise to read the page.

`sim/x4.board` holds GPIO20 (USB detect) low with its button peer. Left undriven, sims after 0.11.7 read it high, and
the firmware sleeps as after a USB-power boot.

Build note (2026-11-19): with a fresh `PLATFORMIO_CORE_DIR` the platform's penv pulls PlatformIO 6.2.0 and the
SCons packages fight mid-build (`No module named 'SCons.Tool.FortranCommon'`, pioarduino/platform-espressif32#529).
Pin it as upstream CI does: `<core>/penv/bin/python -m pip install "pioarduino==6.1.19"`, then build again.

**What runs** (`sim` 0.10.0, build f219eb31, `develop` 5c37b123 plus `sim/`, 2026-11-16):

| Part | In the simulation |
| --- | --- |
| Firmware | `pio run -e default`, flash image `firmware.factory.bin`, booted through the built-in C3 mask ROM |
| ESP32-C3 | released `sim ESP32-C3` model, board file `sim/x4.board` |
| SD card | `sim/peers/sd_spi.py`, a Python SD card in SPI mode (CMD0, 8, 55/41, 58, 16, 17/18, 24/25, ...) over a FAT image built by `sim/run.sh` with `mformat`/`mcopy` (`demo.epub` from `sim/mkepub.py`, `notes.txt`) |
| Panel | `sim/peers/ssd1677.py`, a vendored Python SSD1677 peer: BW and RED RAM, RAM window and counters, dumps an 8-bit PGM of the glass on 0x20 when 0x22 bit 2 is set (grey levels from a 0x32 register waveform, see the peer header); BUSY 1.6 s (full refresh) / 150 ms |
| SPI2 bus | `sim/peers/x4_spi.py`: one peer on `spi2` that sends each byte to the SD card or the panel by reading both chip-select pads (GPIO12, GPIO21). MODELED SIMPLIFICATION, see gap 1 |
| Buttons | `sim/drive.py` sets the SAR ADC pad voltages through `--control-port` (`saradc` properties `ch1`, `ch2`); power button GPIO3 is a scripted GPIO peer. MODELED SIMPLIFICATION: the volts per button are the middle of the firmware's ADC bands, not a measured ladder |

System graph (`sim graph`, with `sim/x4.board`):

```mermaid
flowchart LR
  x4["x4<br/>ESP32-C3"]
  x4_flashdev(["flashdev<br/>SPI.Micron_MT25Q"])
  x4 -- "spi1" --- x4_flashdev
  x4_bus(["bus: SD card + SSD1677 panel<br/>SPI.ScriptedSpiSlave"])
  x4 -- "spi2" --- x4_bus
  x4_btn(["btn: power button<br/>Scripted.ScriptedGpioPeer"])
  x4 -- "sysbus" --- x4_btn
  ctl(["drive.py<br/>control port, SAR ADC ch1/ch2"])
  ctl -. "front buttons" .-> x4
```

**Configurations tried** (measured, this build, 2026-11-16):

| Configuration | Result |
| --- | --- |
| `sim/x4.board`, `sim/run.sh` (SD + panel on one peer, buttons via control port) | PASS: `SD card detected` at 0.908 s; Home at 2.72 s; FileBrowser at 4.45 s; EpubReader after the second Confirm; 10 panel refreshes; reader pages `1/7 14%`, `2/7 29%`, `3/7 43%` reached with the Right button |
| Panel peer only (`sim/scenario.yaml`) | one frame, "SD card error" (the earlier state of this fork) |
| SD peer and panel behind `SPI.SPIMultiplexer` (`MUX=1 sim/run.sh`, `sim/scenario-sd.yaml`) | not working: `SD card not detected (err=0x01 data=0xFF cs=12 ...)`, no frame |
| Native `SPI.SDCard` (`imageFile`) at mux slot 1 | not working: same `SD card not detected` message |
| Same Python SD peer attached directly to `spi2` (no mux) | works: `SD card detected` at 0.908 s |
| Scripted GPIO peer line wired to `saradc@N` as a button | no effect (run timeline identical to a run without it) |
| `env:sim` (UART0 console) | not kept: does not build, `ARDUINO_USB_CDC_ON_BOOT` redefined (`-Werror`) |

**Gaps, with the evidence** (engine or model side; not changed here, no issues filed):
1. **`SPI.SPIMultiplexer` children never receive bytes on ESP32-C3 SPI2 (0.10.0).** `--frames /tmp/f --frames-only spi2`
   logs 98,244 SPI transfers tagged `(spi2 → sd)` in 4 virtual s, including `40 00 00 00 00 95` (CMD0), so the bus
   routes to the child. A debug copy of the Python SD peer printed `on_select` 3 times and `on_transmit` 0 times.
   The native `SPI.SDCard` behind the same mux reports no card. The same peer attached directly to `spi2` gets every
   byte and the firmware logs `SD card detected`. Hence the one-peer workaround above, which reads the two CS pads
   itself. Not root-caused.
2. **No analog drive from scripted peers.** A `Scripted.ScriptedGpioPeer` line into `saradc@1`/`@2` did not change
   what the firmware read. `Analog.Potentiometer` works but is static; the only runtime path found is the write-only
   `ch1`/`ch2` properties of `saradc` on `--control-port` (calibration: with `saradc: fullScale: 3.3`, a pot at 50 %
   reads raw 0x800 and at 100 % 0xFFF, traced with `--trace-symbol InputManager::getButtonFromADC`). The unit of `ch`
   is volts (3.3 idle; the same script in mV did not press).
3. **`--control-port` excludes `--trace-symbol` and every other plain-run tracer** (error text from `sim`), so the
   button run cannot be traced in the same run; tracing was done in separate plain runs.
4. **A released power-button line reads as held.** After the scripted press ends, the line must be driven high
   (`idle` level 1 in `x4.board`); left released the firmware kept seeing the power button (`Screenshot saved`, then
   no input). Cause not confirmed (pad pull model vs firmware): `unverified`.
5. **Presses are timed in wall-clock time** (`--real-time`), so the virtual time of each press moves between runs
   (EpubReader entered at 10.9 s in one run, 18.7 s in another). The results above are not bit-reproducible;
   `unverified` that a fixed virtual-time press schedule exists in the released sim.
6. **Grey levels are a model.** The grayscale pass after a page turn (frames 6, 8, 10 in a run, 0x22 = 0xCC after a
   0x32 waveform) runs the loaded LUTs per pixel (RED/BW bits pick LUT0-3), giving grey anti-aliased edges. The ink
   response per frame (18 frames for a full swing) is assumed, not measured on the X4's glass.
7. Pins: SCLK 8, MOSI 10, EPD CS 21, DC 4, RST 5, BUSY 6, SD MISO 7, SD CS 12, power GPIO3, buttons ADC GPIO1/GPIO2.

Build notes: PlatformIO Core 6.1.18 is refused by the pioarduino platform; 6.2.0 fails with
`No module named 'SCons.Tool.FortranCommon'`; with 6.1.19 the first full build failed with that message at the link
step and the re-run succeeded (about 6 min, then 2 min). `freeink-sdk` is a submodule (`sim/build.sh`
initialises it). Use a scratch `PLATFORMIO_CORE_DIR` (the toolchains are several GB). `sim/frame2png.py` and
`sim/frames2gif.py` are stdlib converters for the PGM dumps; `sim/ctl.py` is a stdlib WebSocket client for the control
port.

**Licence.** `LICENSE` is MIT ("covers original CrossPoint code, except where a file states other terms";
third-party code keeps its own licences; the combined firmware executable is GPLv3 because it includes wolfSSL;
see `licenses/README.md`). GitHub reports the key as `other` because of that addendum.
