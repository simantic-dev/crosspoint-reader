#!/usr/bin/env python3
"""run.py FIRMWARE.bin OUTDIR SECONDS 'confirm@4 confirm@7 ...' [paragraphs]
Runs one CrossPoint X4 image on sim: real SD card image, SSD1677 panel, front buttons and a Bluetooth HID remote.
Everything is in virtual time, so two builds see exactly the same presses."""
import json, os, shutil, subprocess, sys
fw, out, secs, presses = sys.argv[1], os.path.abspath(sys.argv[2]), int(sys.argv[3]), sys.argv[4].split()
paras = sys.argv[5] if len(sys.argv) > 5 else "900"
here = os.path.dirname(os.path.abspath(__file__))
shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/card/.crosspoint")
subprocess.check_call([sys.executable, here + "/mkbook.py", out + "/card/long.epub", paras])
json.dump({"blePageTurnerEnabled": 1},
          open(out + "/card/.crosspoint/settings.json", "w"))
img = out + "/sd.img"
subprocess.check_call(["mformat", "-C", "-i", img, "-T", "131072", "-F", "-c", "1", "::"])
subprocess.check_call(["mcopy", "-s", "-i", img, out + "/card/long.epub", out + "/card/.crosspoint", "::"])
V = {"back": (1, 2.83), "confirm": (1, 2.17), "left": (1, 1.2), "right": (1, 0.0), "up": (2, 1.81), "down": (2, 0.0)}
pts = {1: [[0, 3.3]], 2: [[0, 3.3]]}
for p in presses:
    b, t = p.split("@"); t = float(t); ch, v = V[b]
    pts[ch] += [[t, 3.3], [t + .001, v], [t + .15, v], [t + .151, 3.3]]
board = open(here + "/../sim/x4.board").read()
open(out + "/x4.board", "w").write(board)
json.dump({"machines": {"x4": {"mcu": "ESP32-C3", "elf": os.path.abspath(fw), "overlay": out + "/x4.board",
    "analog": [{"adc": "saradc", "channel": c, "points": pts[c]} for c in (1, 2)],
    "parts": [{"name": "remote", "type": "ble-peer", "script": here + "/remote.py"}]}},
    "media": [{"type": "ble", "connect": ["x4.radio", "x4.remote"]}], "timeout": secs}, open(out + "/scenario.yaml", "w"), indent=1)
env = dict(os.environ, EPD_DUMP=out + "/epd", SD_IMAGE=img)
with open(out + "/uart.log", "w") as u, open(out + "/sim.log", "w") as s:
    rc = subprocess.call([os.environ.get("SIM", "sim"), "run", "--scenario", out + "/scenario.yaml", "--ascii"] + os.environ.get("SIMARGS", "").split(),
                         cwd=here + "/..", env=env, stdout=u, stderr=s)
print("sim exit", rc)
