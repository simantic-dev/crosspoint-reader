#!/usr/bin/env python3
"""run.py CASE OUTDIR: run one feature case from cases.py on the committed image of its board, in virtual time.

Real SD card image, panel, buttons, a Bluetooth keyboard or a Wi-Fi access point as the case asks. Writes uart.log,
sim.log, card/ (the SD card afterwards), transfer.log (Wi-Fi) and one PNG per key press: NN-key.png is the screen as it
stood just before the next press. sim/test.sh runs every case and checks the logs."""
import hashlib, json, os, re, shutil, socket, subprocess, sys, threading
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(os.path.dirname(here)); sys.path[:0] = [here, root + "/sim"]
import books, frame2png
from cases import CASES

LADDER = {"back": (1, 2.83), "confirm": (1, 2.17), "left": (1, 1.2), "right": (1, 0.0), "up": (2, 1.81), "down": (2, 0.0), "wait": (1, 3.3)}
esc = lambda o: json.dumps(o).replace('"', '\\"')

def transfer(out, port, done):
    """Once CrossPoint's web server is up: upload out/sent.epub with its own /upload, fetch it back with /download."""
    while not (os.path.exists(out + "/uart.log") and "Web server started successfully" in open(out + "/uart.log", errors="replace").read()):
        if done.wait(.5): return
    url, book, back = f"http://127.0.0.1:{port}", out + "/sent.epub", out + "/downloaded.epub"
    with open(out + "/transfer.log", "w") as log:
        for cmd in (["-F", "file=@" + book, url + "/upload?path=/"], ["-o", back, url + "/download?path=/sent.epub"]):
            r = subprocess.run(["curl", "-sS", "-m", "60", "-w", "\nHTTP %{http_code}, %{time_total} s\n"] + cmd, capture_output=True, text=True)
            log.write(r.stdout + r.stderr); log.flush()
        for f in (book, back):
            if os.path.exists(f): log.write(hashlib.sha256(open(f, "rb").read()).hexdigest() + " " + os.path.basename(f) + "\n")

def main(name, out):
    c = CASES[name]; out = os.path.abspath(out); shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/put/.crosspoint")
    json.dump(c.get("settings", {}), open(out + "/put/.crosspoint/settings.json", "w"))
    if "book" in c: getattr(books, c["book"])(out + "/put/book.epub")
    img = out + "/sd.img"
    subprocess.check_call(["mformat", "-C", "-i", img, "-T", "131072", "-F", "-c", "1", "::"])
    subprocess.check_call(["mcopy", "-s", "-i", img] + [out + "/put/" + f for f in sorted(os.listdir(out + "/put"))] + ["::"])
    # key@seconds, or key@seconds:hold
    keys = [(k, float(t), float(h or .15)) for k, t, h in re.findall(r"(\w+)@([\d.]+)(?::([\d.]+))?", c.get("keys", ""))]
    m = {"elf": f"{root}/sim/{c['image']}.factory.bin", "overlay": out + "/b.board"}; board = open(f"{root}/sim/{c['board']}.board").read()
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
    if "wifi" in c:
        with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
        # in-engine WPA2 access point with DHCP and a laptop port forward
        s["media"] = [{"type": "wifi", "channel": 1, "connect": ["dut.wifi"], "ap": c["wifi"],
                       "gateway": {"ntp": 1798500000, "forward": [{"host": port, "device": 80}]}}]
    json.dump(s, open(out + "/scenario.yaml", "w"), indent=1)
    done = threading.Event(); client = None
    if "upload" in c:
        getattr(books, c["upload"])(out + "/sent.epub")
        client = threading.Thread(target=transfer, args=(out, port, done)); client.start()
    with open(out + "/uart.log", "w") as u, open(out + "/sim.log", "w") as e:
        rc = subprocess.call([os.environ.get("SIM", "sim"), "run", "--scenario", out + "/scenario.yaml", "--ascii"] + c.get("args", []), cwd=root,
                             env=dict(os.environ, EPD_DUMP=out + "/epd", SD_IMAGE=img, SD_WRITEBACK="1"), stdout=u, stderr=e)
    done.set()
    if client:
        client.join()
    os.makedirs(out + "/card"); subprocess.run(["mcopy", "-s", "-n", "-i", img, "::/", out + "/card"], capture_output=True, stdin=subprocess.DEVNULL)
    if client and os.path.exists(out + "/card/sent.epub"):
        with open(out + "/transfer.log", "a") as log: log.write(hashlib.sha256(open(out + "/card/sent.epub", "rb").read()).hexdigest() + " card/sent.epub\n")
    os.remove(img)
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
    print(name, "sim exit", rc, "frames", len(frames)); return rc

if __name__ == "__main__": sys.exit(main(*sys.argv[1:3]))
