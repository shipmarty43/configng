// SPDX-License-Identifier: GPL-2.0-or-later
/* A RAM-only I2C adapter for the Waveshare guest test. No MMIO or IRQs. */
#include <linux/i2c.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>

static unsigned int touch, pwm, pwm_writes, reports;
module_param(reports, uint, 0400);
module_param(touch, uint, 0600);
module_param(pwm, uint, 0400);
module_param(pwm_writes, uint, 0400);
static u8 mcu[256] = { [0x80] = 0xde }, ft[256];
static u8 pointer[2];
static struct platform_device *parent;

static void touch_report(void)
{
	unsigned int stage = READ_ONCE(touch);
	unsigned int x = stage == 1 ? 137 : 620;
	unsigned int y = stage == 1 ? 92 : 388;

	ft[2] = stage ? 1 : 0;
	ft[3] = 0x80 | (x >> 8); /* contact, tracking slot 0 */
	ft[4] = x;
	ft[5] = y >> 8;
	ft[6] = y;
}

static int transfer(struct i2c_adapter *adapter, struct i2c_msg *msgs, int count)
{
	int i, j;
	for (i = 0; i < count; i++) {
		struct i2c_msg *msg = &msgs[i];
		bool is_touch = msg->addr == 0x38;
		u8 *reg = is_touch ? ft : mcu;
		u8 *pos = &pointer[is_touch];

		if (!is_touch && msg->addr != 0x45)
			return -ENXIO;
		if (!msg->len || (msg->flags & ~(I2C_M_RD | I2C_M_DMA_SAFE)))
			return -EOPNOTSUPP;
		if (msg->flags & I2C_M_RD) {
			if (is_touch) {
				if (*pos == 0)
					WRITE_ONCE(reports, reports + 1);
				touch_report();
			}
			for (j = 0; j < msg->len; j++)
				msg->buf[j] = reg[(*pos)++];
		} else {
			*pos = msg->buf[0];
			for (j = 1; j < msg->len; j++) {
				if (!is_touch && *pos == 0x86) {
					WRITE_ONCE(pwm, msg->buf[j]);
					WRITE_ONCE(pwm_writes, pwm_writes + 1);
				}
				reg[(*pos)++] = msg->buf[j];
			}
		}
	}
	return count;
}

static u32 capabilities(struct i2c_adapter *adapter) { return I2C_FUNC_I2C; }
static const struct i2c_algorithm algo = { .master_xfer = transfer, .functionality = capabilities };
static struct i2c_adapter bus = { .owner = THIS_MODULE, .algo = &algo, .name = "QA Waveshare TWI12" };

static int __init ws_init(void)
{
	int ret;
	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	bus.dev.of_node = of_find_node_by_path("/qa-twi12");
	if (!bus.dev.of_node)
		return -ENODEV;
	parent = platform_device_register_simple("qa-waveshare", -1, NULL, 0);
	if (IS_ERR(parent)) {
		of_node_put(bus.dev.of_node);
		return PTR_ERR(parent);
	}
	bus.dev.parent = &parent->dev;
	ret = i2c_add_adapter(&bus);
	if (ret) {
		platform_device_unregister(parent);
		of_node_put(bus.dev.of_node);
	}
	return ret;
}
static void __exit ws_exit(void)
{
	struct device_node *node = bus.dev.of_node;
	i2c_del_adapter(&bus);
	platform_device_unregister(parent);
	of_node_put(node);
}
module_init(ws_init);
module_exit(ws_exit);
MODULE_LICENSE("GPL");
