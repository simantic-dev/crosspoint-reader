#!/usr/bin/env python3
"""screens.py [SESSION...] [-o OUTDIR]: open CrossPoint's screens with a robot user and report which ones came up.

A session boots a board once and walks through the steps in SESSIONS (language: sim/peers/robot.py). A screen counts as
opened when the firmware logs "Entering activity: <name>" for it. Every opened screen is saved as SESSION/NN-<name>.png."""
import http.server, json, os, re, shutil, signal, socket, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(os.path.dirname(here)); sys.path[:0] = [here, root + "/sim"]
import books, frame2png, server
from screen_routes import SCREENS, SESSIONS

X4C_KEYS = {"confirm": 8, "down": 7, "back": 9, "up": 0, "left": 5, "right": 2, "power": 3}
esc = lambda o: json.dumps(o).replace('"', '\\"')

def crash(port, uart):
    """Over the GDB port: once Home is up, send the CPU to address 0, which is a real instruction-fetch panic."""
    def cmd(s, text):
        s.sendall(b"$" + text + b"#%02x" % (sum(text) & 255))
    for _ in range(100):
        try: s = socket.create_connection(("127.0.0.1", port)); break
        except OSError: time.sleep(.2)
    cmd(s, b"?"); time.sleep(.5); cmd(s, b"c")
    for _ in range(600):
        if "Entering activity: Home" in open(uart, errors="replace").read(): break
        time.sleep(.2)
    s.sendall(b"\x03"); time.sleep(1); cmd(s, b"P0=00000000"); time.sleep(.5); s.sendall(b"+"); cmd(s, b"c")
    s.settimeout(1)
    for _ in range(600):
        try: got = s.recv(4096)
        except TimeoutError: continue
        except OSError: return
        if not got: return
        if b"$T" in got or b"$S" in got: s.sendall(b"+"); cmd(s, b"c")  # a stop at the fault itself: let the firmware handle it

def run(name, out):
    c = SESSIONS[name]; out = f"{out}/{name}"; shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/put/.crosspoint")
    books.plain(out + "/put/book.epub")
    json.dump(c.get("settings", {}), open(out + "/put/.crosspoint/settings.json", "w"))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler); web.log = open(out + "/web.log", "w", buffering=1)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    if "card" in c: c["card"](out + "/put", *(["http://10.0.2.2:%d" % web.server_port] if c.get("wifi") else []))
    img = out + "/sd.img"
    subprocess.check_call(["mformat", "-C", "-i", img, "-T", "131072", "-F", "-c", "1", "::"])
    subprocess.check_call(["mcopy", "-s", "-i", img] + [out + "/put/" + f for f in sorted(os.listdir(out + "/put"))] + ["::"])
    name = c.get("board", "x4c"); board = open(f"{root}/sim/{name}.board").read()
    robot = {"log": out + "/uart.log", "out": out + "/robot.log", "keys": {k: i for i, k in enumerate(X4C_KEYS)}, "steps": c["steps"].split()}
    if name == "x4pro":
        robot.pop("keys")
        board, n = re.subn(r'gt911\.py"(\n.*?config: ").*?"\n', lambda m: 'robot_touch.py"' + m[1] + esc({"pins": False, "robot": robot}) + '"\n', board, flags=re.S)
    else:
        peer = "\nbtn: Scripted.ScriptedGpioPeer @ none\n    file: \"sim/peers/robot.py\"\n    config: \"" + esc(robot) + "\"\n    numberOfGpios: 7\n"
        peer += "".join(f"    {i} -> gpio@{p}\n" for i, p in enumerate(X4C_KEYS.values()))
        board, n = re.subn(r"\nbtn: .*?(?=\ngpio:)", lambda m: peer, board, flags=re.S)
    assert n == 1
    if c.get("no_card"): board, n = re.subn(r"\ncard: .*?\n\n", "\n\n", board, flags=re.S); assert n == 1
    open(out + "/b.board", "w").write(board)
    s = {"machines": {"dut": {"mcu": "ESP32-S3-WROOM-1-N16R8", "elf": root + f"/sim/{name}.factory.bin", "overlay": out + "/b.board"}}, "timeout": 900}
    if c.get("wifi"): s["media"] = [{"type": "wifi", "channel": 1, "connect": ["dut.wifi"], "ap": {"ssid": "simnet", "password": "11111111"}, "gateway": {"ntp": 1798500000}}]
    if c.get("crash"):
        with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
        s["machines"]["dut"]["gdbPort"] = port
        threading.Thread(target=crash, args=(port, out + "/uart.log"), daemon=True).start()
    json.dump(s, open(out + "/scenario.yaml", "w"), indent=1)
    open(out + "/uart.log", "w").close()
    t0 = time.time()
    with open(out + "/uart.log", "a") as u, open(out + "/sim.log", "w") as e:
        p = subprocess.Popen([os.environ.get("SIM", "sim"), "run", "--scenario", out + "/scenario.yaml", "--ascii"] + (["--pace", "3"] if c.get("wifi") else []), cwd=root,
                             env=dict(os.environ, EPD_DUMP=out + "/epd", SD_IMAGE=img), stdout=u, stderr=e)
        while p.poll() is None and time.time() - t0 < 600:
            time.sleep(.5)
            if os.path.exists(out + "/robot.log") and re.search(r"DONE|FAIL", open(out + "/robot.log").read()): break
        if p.poll() is None: p.send_signal(signal.SIGINT); p.wait()
    web.shutdown()
    pictures(out)
    os.remove(img)
    return time.time() - t0

def pictures(out):
    """For each screen the robot waited for, the last panel frame before its next key press."""
    events = [(float(l.split()[0]), l.split(None, 1)[1].strip()) for l in open(out + "/robot.log")]
    frames = [(float(t), int(n)) for n, t in re.findall(r"EPD frame (\d+) at ([\d.]+) s", open(out + "/sim.log").read())]
    for i, (t, what) in enumerate(events):
        if what[0] != ">": continue
        end = next((t2 for t2, w in events[i + 1:] if w[0] not in "><~" and w[:6] != "pause:"), 1e9)
        done = [n for ts, n in frames if ts <= end]
        if done:
            w, h, d = frame2png.transpose(*frame2png.read_pgm(open(f"{out}/epd-{done[-1]:03d}.pgm", "rb").read()))
            d = b"".join(d[y * w:(y + 1) * w][::-1] for y in range(h))
            frame2png.write_png(frame2png.Path(f"{out}/{i:03d}-{what[1:]}.png"), w, h, d)
    for f in os.listdir(out):
        if f.startswith("epd-"): os.remove(out + "/" + f)

def main(argv):
    out = os.path.abspath(argv.pop(argv.index("-o") + 1)) if "-o" in argv else os.path.abspath("screens")
    names = [a for a in argv if a != "-o"] or list(SESSIONS); os.makedirs(out, exist_ok=True); rc = 0; seen = set()
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as ex: took = list(ex.map(lambda n: run(n, out), names))
    for n, t in zip(names, took):
        robot, log = open(f"{out}/{n}/robot.log").read(), open(f"{out}/{n}/uart.log", errors="replace").read()
        seen |= set(re.findall(r"Entering activity: (\w+)", log))
        bad = re.findall(r"FAIL .*", robot) + re.findall(r"Guru Meditation.*|abort\(\) was called.*|assert failed.*", log)
        if SESSIONS[n].get("crash"): bad = [b for b in bad if b.startswith("FAIL")]
        if "DONE" not in robot or "FAIL" in robot or bad: rc = 1
        print("%-5s %-12s %4.0f s %s" % ("FAIL" if bad or "DONE" not in robot else "ok", n, t, "; ".join(bad)))
    print("screens opened: %d of %d" % (len(seen & set(SCREENS)), len(SCREENS)))
    missing = [s for s in SCREENS if s not in seen]
    if set(names) == set(SESSIONS):
        print("not opened:", ", ".join(missing) or "none")
        if missing: rc = 1
    if seen - set(SCREENS): print("new screens, not in SCREENS:", ", ".join(sorted(seen - set(SCREENS)))); rc = 1
    return rc

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
