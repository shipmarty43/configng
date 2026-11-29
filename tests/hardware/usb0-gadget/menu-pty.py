"""Click the packaged USBR01 TUI using real dialog and a recording backend."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pexpect

lib = Path(sys.argv[1]).resolve()
assert (lib/"config.system.sh").is_file() and (lib/"config.functions.sh").is_file()
with TemporaryDirectory() as temp:
    root = Path(temp)
    script = root/"menu"
    script.write_text('''#!/bin/bash
set -e
declare -A module_options menu_options
source "$QA_LIB/config.system.sh"
source "$QA_LIB/config.functions.sh"
DIALOG=dialog BACKTITLE='Zero 2W USB0 test'
_usb_role_zero2w() { return 0; }
_usb0_function() { echo "$*" >> "$QA_REQUESTS"; echo "USB0 saved: $2"; }
module_usb_role select
''')
    script.chmod(0o755)
    for index, profile in enumerate(("off","acm","ecm","ncm","acm+ecm","acm+ncm")):
        requests = root/profile
        env = dict(os.environ, TERM="xterm", LC_ALL="C.UTF-8", QA_LIB=str(lib), QA_REQUESTS=str(requests))
        with pexpect.spawn(str(script),env=env,encoding="utf-8",dimensions=(35,115),timeout=8) as tty:
            tty.expect_exact("USB0 device functions")
            tty.send("\x1bOB"*4+"\r")
            tty.expect_exact("Choose the USB interfaces")
            tty.send("\x1bOB"*index+"\r")
            tty.expect_exact("Changing the profile")
            tty.send("\x1bOD\r")
            tty.expect_exact("USB0 saved")
            tty.send("\r")
            tty.expect(pexpect.EOF)
        assert tty.exitstatus==0 and requests.read_text().splitlines()==["set "+profile,"status"]
        print("PASS packaged native dialog selection",profile)
