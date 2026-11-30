"""Select PAL through the installed CVBS01 terminal menu."""
import os
import pty
import select
import signal
import time
pid, fd = pty.fork()
if not pid:
    os.environ.update(TERM="xterm", LC_ALL="C.UTF-8")
    os.execl("/usr/bin/armbian-config-zero2w","armbian-config-zero2w","--cmd","CVBS01")
def until(marker):
    text = bytearray()
    end = time.monotonic()+100
    while marker not in text:
        if time.monotonic()>end:
            raise RuntimeError(f"Menu timeout waiting for {marker!r}: {bytes(text[-1300:])!r}")
        if select.select([fd],[],[],1)[0]:
            text.extend(os.read(fd,8192))
try:
    until(b"Composite PAL")
    os.write(fd,b"\x1bOB")  # xterm application cursor down
    time.sleep(.2)
    os.write(fd,b"\r")
    until(b"Video output at next boot")
    os.write(fd,b"\r")
    print("PASS CVBS01 interactive PTY selected PAL")
finally:
    os.close(fd)
    try: os.killpg(pid,signal.SIGTERM)
    except ProcessLookupError: pass
    os.waitpid(pid,0)
