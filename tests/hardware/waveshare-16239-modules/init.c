/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <unistd.h>

static char proof[512] __attribute__((aligned(4096)));

static int load_and_unload(const char *file, const char *name)
{
	char path[160];
	int fd = open(file, O_RDONLY);

	if (fd < 0 || syscall(SYS_finit_module, fd, "", 0))
		return errno;
	close(fd);
	snprintf(path, sizeof(path), "/sys/module/%s", name);
	if (access(path, F_OK) || syscall(SYS_delete_module, name, O_NONBLOCK))
		return errno;
	return access(path, F_OK) == 0 ? EBUSY : 0;
}

int main(void)
{
	struct utsname uts;
	char line[512], nonce[64] = "";
	FILE *cmdline;
	char *arg;

	if (mount("proc", "/proc", "proc", 0, NULL) ||
	    mount("sysfs", "/sys", "sysfs", 0, NULL) || uname(&uts))
		return 1;
	cmdline = fopen("/proc/cmdline", "r");
	if (!cmdline || !fgets(line, sizeof(line), cmdline))
		return 1;
	fclose(cmdline);
	arg = strstr(line, "lcd_nonce=");
	if (!arg || sscanf(arg + strlen("lcd_nonce="), "%63s", nonce) != 1)
		return 1;
	int mcu = load_and_unload("/rpi-panel-attiny-regulator.ko", "rpi_panel_attiny_regulator");
	int touch = load_and_unload("/edt-ft5x06.ko", "edt_ft5x06");
	snprintf(proof, sizeof(proof), "LCD16239 guest %s %s load-unload MCU=%d touch=%d DONE",
		 nonce, uts.release, mcu, touch);
	__asm__ volatile("" : : "r"(proof) : "memory");
	reboot(RB_POWER_OFF);
	pause();
	return 0;
}
