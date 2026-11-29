/* SPDX-License-Identifier: GPL-2.0 */
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/gpio.h>
#include <linux/spi/spidev.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int open_pio(void)
{
    glob_t chips;
    int chip = -1;
    if (glob("/dev/gpiochip*", 0, NULL, &chips)) return -1;
    for (size_t i = 0; i < chips.gl_pathc; ++i) {
        struct gpiochip_info info;
        chip = open(chips.gl_pathv[i], O_RDWR);
        if (chip < 0) continue;
        if (!ioctl(chip, GPIO_GET_CHIPINFO_IOCTL, &info) && !strcmp(info.label, "qa-a733-bank.0"))
            break;
        close(chip);
        chip = -1;
    }
    globfree(&chips);
    return chip;
}

int main(void)
{
    int chip = open_pio();
    int spi = open("/dev/spidev3.0", O_RDWR);
    struct gpio_v2_line_request req = { .offsets = {39}, .num_lines = 1 };
    req.config.flags = GPIO_V2_LINE_FLAG_INPUT;
    if (chip < 0 || spi < 0 || ioctl(chip, GPIO_V2_GET_LINE_IOCTL, &req) != -1 || errno != EBUSY)
        return 1;
    uint8_t tx[] = {0xc0, 0}, rx[2];
    struct spi_ioc_transfer msg = { .tx_buf=(uintptr_t)tx, .rx_buf=(uintptr_t)rx,
        .len=sizeof(tx), .speed_hz=500000, .bits_per_word=8 };
    for (int i = 0; i < 32; ++i)
        if (ioctl(spi, SPI_IOC_MESSAGE(1), &msg) != 2 || rx[1] != 0x24) return 1;
    unsigned int sidebands[] = {40, 98}; /* PB8 BUSY and PD2 DIO1 */
    memcpy(req.offsets, sidebands, sizeof(sidebands));
    req.num_lines = 2;
    if (ioctl(chip, GPIO_V2_GET_LINE_IOCTL, &req)) return 1;
    struct gpio_v2_line_values values = {.mask=3};
    for (unsigned int sample = 0; sample < 4; ++sample) {
        FILE *fixture = fopen("/sys/module/qa_gpio/parameters/hat_inputs", "w");
        if (!fixture || fprintf(fixture, "%u", sample) < 0 || fclose(fixture)) return 1;
        if (ioctl(req.fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &values) || values.bits != sample)
            return 1;
    }
    puts("PASS 32 GetStatus replies 0x24; kernel owns CS40; all four BUSY/DIO1 input combinations");
    return 0;
}
