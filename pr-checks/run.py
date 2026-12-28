#!/usr/bin/env python3
"""run.py CASE FIRMWARE.bin OUTDIR: run one case from cases.py on a simulated CrossPoint board.

FIRMWARE.bin is a firmware.factory.bin you built, or the firmware.bin / firmware-x4c.bin a CrossPoint CI run publishes.

Real SD card image, panel, buttons and (if the case asks) a Bluetooth HID keyboard. All in virtual time, so two builds
get exactly the same presses. Writes uart.log, sim.log, card/ (the SD card afterwards) and one PNG per key press:
NN-key.png is the screen as it stood just before the next press."""
import json, os, re, shutil, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here); sys.path[:0] = [here, root + "/sim"]
import books, frame2png
from cases import CASES

LADDER = {"back": (1, 2.83), "confirm": (1, 2.17), "left": (1, 1.2), "right": (1, 0.0), "up": (2, 1.81), "down": (2, 0.0)}
esc = lambda o: json.dumps(o).replace('"', '\\"')

def main(name, fw, out):
    c = CASES[name]; out = os.path.abspath(out); shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/put/.crosspoint")
    json.dump(c.get("settings", {}), open(out + "/put/.crosspoint/settings.json", "w"))
    if "book" in c: getattr(books, c["book"])(out + "/put/book.epub")
    img = out + "/sd.img"
    subprocess.check_call(["mformat", "-C", "-i", img, "-T", "131072", "-F", "-c", "1", "::"])
    subprocess.check_call(["mcopy", "-s", "-i", img] + [out + "/put/" + f for f in sorted(os.listdir(out + "/put"))] + ["::"])
    d = open(fw, "rb").read()
    if d[0x8000:0x8002] != b"\xaa\x50":  # app only (CI artifact): add the bootloader and partition table
        d = open(f"{root}/sim/" + {"x4": "firmware", "x4c": "x4c"}[c["board"]] + ".factory.bin", "rb").read(0x10000) + d
    open(out + "/flash.bin", "wb").write(d)
    # key@seconds, or key@seconds:hold
    keys = [(k, float(t), float(h or .15)) for k, t, h in re.findall(r"(\w+)@([\d.]+)(?::([\d.]+))?", c.get("keys", ""))]
    m = {"elf": out + "/flash.bin", "overlay": out + "/b.board"}; board = open(f"{root}/sim/{c['board']}.board").read()
    if c["board"] == "x4":
        m["mcu"] = "ESP32-C3"; pts = {1: [[0, 3.3]], 2: [[0, 3.3]]}; holds = [dict(line=0, at_ms=1, for_ms=1500, level=0)]
        for k, t, h in keys:
            if k == "power": holds.append(dict(line=0, at_ms=round(t * 1000), for_ms=round(h * 1000), level=0)); continue
            ch, v = LADDER[k]; pts[ch] += [[t, 3.3], [t + .001, v], [t + h, v], [t + h + .001, 3.3]]
        m["analog"] = [{"adc": "saradc", "channel": n, "points": pts[n]} for n in (1, 2)]
        board, n = re.subn(r'(pin_script\.py"\n    config: ").*"\n', lambda k: k[1] + esc({"idle": {"0": 1, "1": 0}, "holds": holds}) + '"\n', board); assert n == 1
    else: m["mcu"] = "ESP32-S3-WROOM-1-N16R8"
    for a, b in c.get("board_edit", []): assert a in board, a; board = board.replace(a, b)
    open(out + "/b.board", "w").write(board)
    s = {"machines": {"dut": m}, "timeout": c["secs"]}
    if "remote" in c:
        m["parts"] = [{"name": "remote", "type": "ble-peer", "script": f"{here}/{c['remote']}"}]
        s["media"] = [{"type": "ble", "connect": ["dut.radio", "dut.remote"]}]
    json.dump(s, open(out + "/scenario.yaml", "w"), indent=1)
    with open(out + "/uart.log", "w") as u, open(out + "/sim.log", "w") as e:
        rc = subprocess.call([os.environ.get("SIM", "sim"), "run", "--scenario", out + "/scenario.yaml", "--ascii"], cwd=root,
                             env=dict(os.environ, EPD_DUMP=out + "/epd", SD_IMAGE=img), stdout=u, stderr=e)
    os.makedirs(out + "/card"); subprocess.run(["mcopy", "-s", "-n", "-i", img, "::/", out + "/card"], capture_output=True, stdin=subprocess.DEVNULL)
    os.remove(img); os.remove(out + "/flash.bin")
    frames = [(float(t), int(n)) for n, t in re.findall(r"EPD frame (\d+) at ([\d.]+) s", open(out + "/sim.log").read())]
    lead = "boot"
    for i, (k, t) in enumerate([(k, t) for k, t, _ in keys] + [("end", c["secs"])]):
        done = [n for ts, n in frames if ts <= t]
        if done:
            w, h, d = frame2png.transpose(*frame2png.read_pgm(open(f"{out}/epd-{done[-1]:03d}.pgm", "rb").read()))
            if c["board"] != "x4": d = b"".join(d[y * w:(y + 1) * w][::-1] for y in range(h))
            frame2png.write_png(frame2png.Path(f"{out}/{i:02d}-{lead}.png"), w, h, d)
        lead = k
    for f in os.listdir(out):
        if f.startswith("epd-"): os.remove(out + "/" + f)
    print(name, os.path.basename(fw), "sim exit", rc, "frames", len(frames)); return rc

if __name__ == "__main__": sys.exit(main(*sys.argv[1:4]))
