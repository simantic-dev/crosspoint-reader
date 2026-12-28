HOLDS = " ".join(f"down@{t}:1.2" for t in (15, 27, 39, 51))
CASES = {
    "crosspoint-4723": dict(board="x4", book="plain", secs=66, settings={"longPressButtonBehavior": 2, "sideButtonFollowOrientation": 1}, keys="confirm@5 confirm@9 " + HOLDS),
    "crosspoint-4239": dict(board="x4", book="notes", secs=72,
        # open the note from the menu, take its [back] link the same way (the menu remembers the item), read two pages on, press Back
        keys="confirm@5 confirm@9 confirm@16 down@19 confirm@22 confirm@29 confirm@33 down@43 down@50 back@58"),
    "freeink-sdk-320": dict(board="x4", book="plain", secs=100, remote="keychron.py", settings={"blePageTurnerEnabled": 1},
        # Settings > Bluetooth > pair the keyboard, then open the book; from there only the keyboard acts
        keys="up@5 confirm@8 up@11 confirm@14 down@17 confirm@20 down@24 confirm@27 down@44 confirm@46 back@52 back@55 back@58 down@62 confirm@65 confirm@69"),
    "freeink-sdk-241": dict(board="x4", book="plain", secs=100, remote="mediakeys.py", settings={"blePageTurnerEnabled": 1},
        # Settings > Bluetooth > pair the remote, then open the book; from there only the remote acts
        keys="up@5 confirm@8 up@11 confirm@14 down@17 confirm@20 down@24 confirm@27 down@44 confirm@46 back@52 back@55 back@58 down@62 confirm@65 confirm@69"),
    "freeink-sdk-321": dict(board="x4c", book="plain", secs=14, board_edit=[("sim/peers/cw2017.py", "pr-checks/cw2017_log.py")]),
}
