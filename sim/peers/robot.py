# A user made of code: presses a board's keys in virtual time, reacting to the firmware's own log. The log is this run's uart.log, which sim writes line by line, so a run
# repeats exactly however busy the host is.
#
# config: {"log": path, "out": path, "keys": {"confirm": 0, ...}, "steps": [...]}; key lines are active low.
# Steps: "down" press; "down*3" three presses; "hold:back" 1.5 s press; ">Settings" wait for CrossPoint to enter that
# screen, "<Settings" to leave it; "~some_text" wait for the log to hold "some text"; "pause:2" seconds.
# Waits look at the log since the last press, give up after 20 s, and are followed by 1.5 s for the panel to draw.
# Writes one line per event to "out"; the last is DONE or "FAIL <step>".
POLL, PRESS, GAP, SETTLE, LIMIT = 50_000, 150_000, 450_000, 1_500_000, 20_000_000  # us


class Slave:
    def __init__(self, ctx):
        self.ctx, c = ctx, ctx.config
        self.keys, self.log, self.out = c["keys"], open(c["log"], errors="replace"), open(c["out"], "w", buffering=1)
        self.steps = []
        for s in c["steps"]:
            k, _, n = s.partition("*")
            self.steps += [k] * int(n) if n.isdigit() else [s]
        self.seen, self.down, self.since, self.ended = "", None, 0, False
        for line in self.keys.values():
            ctx.gpio(line).set(True)
        ctx.schedule_oneshot(POLL)

    def note(self, what):
        self.out.write("%.3f %s\n" % (self.ctx.now_us / 1e6, what))

    def on_timer(self):
        self.seen += self.log.read()
        self.ctx.schedule_oneshot(self.step() or POLL)

    def step(self):
        if self.down is not None:
            self.ctx.gpio(self.down).set(True)
            self.down = None
            return GAP
        if not self.steps:
            if not self.ended:  # after the last step's settle time, so its screen has been drawn
                self.note("DONE")
                self.ended = True
            return 1_000_000
        s, now = self.steps[0], self.ctx.now_us
        self.since = self.since or now
        if s[0] in "><~":
            want = {">": "Entering activity: %s\n", "<": "Exiting activity: %s\n", "~": "%s"}[s[0]] % s[1:].replace("_", " ")
            if want not in self.seen.replace("\r", ""):
                if now - self.since > LIMIT:
                    self.note("FAIL " + s)
                    self.steps, self.ended = [], True
                return POLL
            wait = SETTLE
        elif s.startswith("pause:"):
            wait = int(float(s[6:]) * 1e6)
        else:
            self.seen = ""
            self.down = self.keys[s.replace("hold:", "")]
            self.ctx.gpio(self.down).set(False)
            wait = 1_500_000 if s.startswith("hold:") else PRESS
        self.note(s)
        self.steps.pop(0)
        self.since = 0
        return wait
