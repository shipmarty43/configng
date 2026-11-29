"""Check production Linux backlight and evdev endpoints against the QEMU I2C fixture."""
import os
from pathlib import Path
import select
import struct
import time

params = Path("/sys/module/qa_ws_i2c/parameters")
event = struct.Struct("@llHHi")


def wait_for(probe, message):
    end = time.monotonic() + 12
    while time.monotonic() < end:
        result = probe()
        if result:
            return result
        time.sleep(.025)
    raise AssertionError(message)


def client(addr):
    for p in Path("/sys/bus/i2c/devices").glob("*-" + addr):
        if (p.parent / ("i2c-" + p.name.split("-")[0]) / "name").read_text().strip() == "QA Waveshare TWI12" and (p / "driver").exists():
            return p.resolve()


def number(path):
    return int(path.read_text())


def frame(fd, check):
    end = time.monotonic() + 8
    events = []
    while time.monotonic() < end:
        if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
            break
        for _, _, kind, code, value in event.iter_unpack(os.read(fd, 32 * event.size)):
            if (kind, code) == (0, 0):  # EV_SYN / SYN_REPORT
                if check(events):
                    return events
                events.clear()
            else:
                events.append((kind, code, value))
    raise AssertionError("Expected evdev frame did not arrive")


mcu = wait_for(lambda: client("0045"), "ATtiny driver did not bind")
ts = wait_for(lambda: client("0038"), "EDT driver did not bind")
assert (mcu / "driver/module").resolve().name == "rpi_panel_attiny_regulator"
assert (ts / "driver/module").resolve().name == "edt_ft5x06"
print("PASS bound production I2C drivers", mcu.name, ts.name)
backlight, = mcu.glob("backlight/*")
assert number(backlight / "max_brightness") == 255
for level in (0, 17, 128, 255, 0):
    before = number(params / "pwm_writes")
    (backlight / "brightness").write_text(str(level))
    assert number(backlight / "brightness") == level
    assert number(params / "pwm_writes") > before and number(params / "pwm") == level
    print(f"PASS brightness {level} -> ATtiny 0x45 register 0x86 = {level}")

node, = ts.glob("input/input*/event*")
before = number(params / "reports")
with (Path("/dev/input") / node.name).open("rb", buffering=0) as stream:
    fd = stream.fileno()
    os.set_blocking(fd, False)
    wait_for(lambda: number(params / "reports") > before, "Touch polling did not start")
    for stage, x, y in ((1,662,387), (2,179,91)):
        (params / "touch").write_text(str(stage))
        got = frame(fd, lambda e: (3,53,x) in e and (3,54,y) in e)
        if stage == 1:
            assert any(k==3 and c==57 and v>=0 for k,c,v in got) and (1,330,1) in got
        print(f"PASS evdev {node.name} {'press' if stage == 1 else 'move'} ABS_MT_POSITION_X/Y {x}/{y}")
    (params / "touch").write_text("0")
    frame(fd, lambda e: (3,57,-1) in e and (1,330,0) in e)
    print("PASS evdev release ABS_MT_TRACKING_ID=-1 BTN_TOUCH=0 SYN_REPORT")
