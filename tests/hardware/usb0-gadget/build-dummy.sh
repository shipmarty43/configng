#!/bin/bash
# Test-only UDCs: map the SECOND virtual controller to USB0, with a decoy first.
set -euo pipefail
src=$(realpath "${1:?kernel source tree}")
headers=$(realpath "${2:?prepared matching ARM64 headers}")
mkdir "${3:?new module build directory}"; build=$(realpath "$3")
python3 - "$src" "$build" <<'PY'
from pathlib import Path
import sys
src, build = map(Path,sys.argv[1:])
s = (src/"drivers/usb/gadget/udc/dummy_hcd.c").read_text()
start = s.index("static int __init dummy_hcd_init(void)")
pos = s.index("if (usb_disabled())",start)
s = s[:pos]+s[pos:].replace("if (usb_disabled())",'if (!of_machine_is_compatible("linux,dummy-virt") || usb_disabled())',1)
pos = s.index("retval = platform_device_add_data(the_udc_pdev[i]",start)
s = s[:pos]+'''the_udc_pdev[i]->dev.of_node = of_find_node_by_path(
                        i == 1 ? "/soc/usb@5100000" : "/qa-unrelated-udc");
                '''+s[pos:]
(build/"dummy_hcd.c").write_text("#include <linux/of.h>\n"+s)
(build/"Makefile").write_text("obj-m := dummy_hcd.o\n")
PY
make -s -j2 -C "$headers" ARCH=arm64 CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}" M="$build" modules
