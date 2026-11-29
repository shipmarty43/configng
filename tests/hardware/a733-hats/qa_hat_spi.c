// SPDX-License-Identifier: GPL-2.0
/* Memory-only host. Accept exactly one read-only SX1262 command. */
#include <linux/gpio/consumer.h>
#include <linux/gpio/driver.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/spi/spi.h>

static struct platform_device *host;
static struct device_node *bus;

static int read_cs(char *buf, const struct kernel_param *param)
{
    struct device *dev = bus_find_device_by_name(&spi_bus_type, NULL, "spi3.0");
    int value;
    struct gpio_desc *cs;
    if (!dev)
        return -ENODEV;
    cs = spi_get_csgpiod(to_spi_device(dev), 0);
    value = cs ? gpiod_get_raw_value(cs) : -ENODEV;
    put_device(dev);
    return value < 0 ? value : sysfs_emit(buf, "%d\n", value);
}
static const struct kernel_param_ops cs_ops = { .get = read_cs };
module_param_cb(cs_raw, &cs_ops, NULL, 0444);

static int transfer(struct spi_controller *ctl, struct spi_device *spi, struct spi_transfer *x)
{
    struct gpio_desc *cs = spi_get_csgpiod(spi, 0);
    const u8 *tx = x->tx_buf;
    u8 *rx = x->rx_buf;
    struct gpio_chip *chip;

    if (!cs || !gpiod_is_active_low(cs) || gpiod_get_raw_value(cs) != 0)
        return -EIO;
    chip = gpiod_to_chip(cs);
    if (strcmp(chip->label, "qa-a733-bank.0") || chip->get_direction(chip, 39) != 0 ||
        chip->get(chip, 39) != 0 || !tx || !rx || x->len != 2 || tx[0] != 0xc0 ||
        tx[1] != 0 || x->speed_hz != 500000 || (spi->mode & (SPI_CPOL | SPI_CPHA | SPI_CS_HIGH)))
        return -EINVAL;
    rx[0] = 0;
    rx[1] = 0x24;
    return 0;
}

static int __init fixture_init(void)
{
    struct spi_controller *ctl;
    int ret;

    if (!of_machine_is_compatible("linux,dummy-virt") || !of_machine_is_compatible("xunlong,orangepi-zero3w"))
        return -ENODEV;
    bus = of_find_node_by_path("/soc@3000000/spi@2543000");
    if (!bus)
        return -ENODEV;
    host = platform_device_register_simple("qa-hat-spi", -1, NULL, 0);
    if (IS_ERR(host)) {
        ret = PTR_ERR(host);
        goto put;
    }
    host->dev.of_node = bus;
    ctl = devm_spi_alloc_master(&host->dev, 0);
    if (!ctl) {
        ret = -ENOMEM;
        goto fail;
    }
    ctl->dev.of_node = bus;
    ctl->bus_num = 3;
    ctl->num_chipselect = 1;
    ctl->max_speed_hz = 100000000;
    ctl->use_gpio_descriptors = true;
    ctl->transfer_one = transfer;
    ret = devm_spi_register_controller(&host->dev, ctl);
    if (!ret)
        return 0;
fail:
    platform_device_unregister(host);
put:
    of_node_put(bus);
    return ret;
}
static void __exit fixture_exit(void)
{
    platform_device_unregister(host);
    of_node_put(bus);
}
module_init(fixture_init);
module_exit(fixture_exit);
MODULE_LICENSE("GPL");
