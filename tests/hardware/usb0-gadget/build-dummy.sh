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
s = s[:pos]+'''if (i == 1)
                        the_udc_pdev[i]->dev.parent = &qa_usb0->dev;
                the_udc_pdev[i]->dev.of_node = of_find_node_by_path(
                        i == 1 ? "/soc/usb@5100000" : "/qa-unrelated-udc");
                '''+s[pos:]
# Mirror the sunxi parent's kernel name as well as its OF identity. This lets
# an unmodified packaged udev rule see the real UDC add/coldplug event.
s = s.replace("static int __init dummy_hcd_init(void)",
              "static struct platform_device *qa_usb0;\nstatic int __init dummy_hcd_init(void)")
s = s.replace("module_init(dummy_hcd_init);", """static int __init qa_init(void)
{
        int ret;
        if (!of_machine_is_compatible("linux,dummy-virt"))
                return -ENODEV;
        qa_usb0 = platform_device_register_simple("5100000.usb", PLATFORM_DEVID_NONE, NULL, 0);
        if (IS_ERR(qa_usb0))
                return PTR_ERR(qa_usb0);
        ret = dummy_hcd_init();
        if (ret)
                platform_device_unregister(qa_usb0);
        return ret;
}
module_init(qa_init);""")
s = s.replace("module_exit(dummy_hcd_cleanup);", """static void __exit qa_exit(void)
{
        dummy_hcd_cleanup();
        platform_device_unregister(qa_usb0);
}
module_exit(qa_exit);""")
(build/"dummy_hcd.c").write_text("#include <linux/of.h>\n"+s)
(build/"Makefile").write_text("obj-m := dummy_hcd.o\n")
PY
make -s -j2 -C "$headers" ARCH=arm64 CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}" M="$build" modules
# The same initramfs fixture boots the stock and combined builds. Split BTF
# refers to only one vmlinux and is unnecessary for the virtual UDC operations.
"${CROSS_COMPILE:-aarch64-linux-gnu-}objcopy" --remove-section=.BTF --remove-section=.BTF.base "$build/dummy_hcd.ko"
