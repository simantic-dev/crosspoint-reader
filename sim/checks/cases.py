SWIPE = r'\"for_ms\": 250}'
PRO_POWER = r'''btn: Scripted.ScriptedGpioPeer @ none
    file: "sim/peers/pin_script.py"
    config: "{\"idle\": {\"0\": 1}, \"holds\": [{\"line\": 0, \"at_ms\": 28000, \"for_ms\": 1500, \"level\": 0}, {\"line\": 0, \"at_ms\": 40000, \"for_ms\": 1500, \"level\": 0}]}"
    numberOfGpios: 1
    0 -> gpio@3

gpio:
'''
CASES = {
    # Open the book, go to page 2, power button: deep sleep. Power button again: wakes into the same page.
    "wake-x4": dict(board="x4", image="firmware", book="plain", secs=48, keys="confirm@5 confirm@9 right@18 right@22 power@28:1.5 power@40:1.5 wait@47"),
    # The same on the X4 Pro: x4pro.board's taps and swipe, one more swipe, and the power key on GPIO3.
    "wake-x4pro": dict(board="x4pro", image="x4pro", book="plain", secs=48, keys="tapbrowse@4.7 tapbook@6 swipe@10 swipe@18 power@28:1.5 power@40:1.5 wait@47",
        board_edit=[(SWIPE, SWIPE + r', {\"at_ms\": 18000, \"x\": 400, \"y\": 400, \"to_x\": 100, \"to_y\": 400, \"for_ms\": 250}'), ("gpio:\n", PRO_POWER)]),
    # Settings > Bluetooth > pair the keyboard, then open the book; from there only the keyboard acts.
    "bluetooth": dict(board="x4", image="firmware", book="plain", secs=100, remote="keychron.py", settings={"blePageTurnerEnabled": 1},
        keys="up@5 confirm@8 up@11 confirm@14 down@17 confirm@20 down@24 confirm@27 down@44 confirm@46 back@52 back@55 back@58 down@62 confirm@65 confirm@69"),
    # Home > File Transfer > Join Network > simnet > password 11111111 > save. run.py then uploads sent.epub through the
    # reader's web server and downloads it again (transfer.log). Back, Browse Files, open the uploaded book.
    "wifi": dict(board="x4", image="firmware", book="plain", secs=125, args=["--pace", "3"], upload="sent", wifi={"ssid": "simnet", "password": "11111111"},
        keys="up@5 up@8 confirm@11 confirm@15 confirm@28 confirm@32 confirm@34 confirm@36 confirm@38 confirm@40 confirm@42 confirm@44 confirm@46 up@49 left@52 confirm@55 confirm@63 back@90 confirm@102 down@110 confirm@115"),
}
