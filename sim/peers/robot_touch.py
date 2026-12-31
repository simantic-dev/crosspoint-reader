# The robot user (robot.py) on a GT911 touch board: the same steps, with touches in the controller's coordinates:
# "tap:240,345" and "swipe:x,y,x2,y2". "hold:tap:..." is a long press.
import importlib.util, os


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(globals().get("__file__") or "sim/peers/x"), name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


robot, gt911 = _load("robot"), _load("gt911")


class Keys(dict):
    def __missing__(self, key):
        return key


class Finger:
    """What the robot sees as its ctx: a "pin" named by the step, and a timer the scan loop below runs."""
    def __init__(self, touch, config):
        self.touch, self.config, self.due = touch, dict(config, keys=Keys()), 0

    now_us = property(lambda self: self.touch.ctx.now_us)

    def schedule_oneshot(self, us):
        self.due = self.now_us + us

    def gpio(self, step):
        self.step = step
        return self

    def set(self, released):
        if released:
            self.touch.touches = []
            return
        n = [int(v) for v in self.step.split(":")[1].split(",")]
        t = {"at_ms": self.now_us / 1000, "x": n[0], "y": n[1], "for_ms": 1e6}
        if len(n) == 4:
            t.update(to_x=n[2], to_y=n[3], for_ms=200)
        self.touch.touches = [t]


class Slave(gt911.Slave):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.finger = Finger(self, ctx.config["robot"])
        self.user = robot.Slave(self.finger)

    def on_timer(self):
        super().on_timer()
        if self.ctx.now_us >= self.finger.due:
            self.user.on_timer()
