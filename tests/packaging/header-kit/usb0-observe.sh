#!/bin/sh
# udev RUN observer in the guest only. Record the completed ADD rules before a
# later UDC change replaces the udev database entry. No device/service writes.
printf '%s %s %s\n' "$ACTION" "$DEVPATH" "${SYSTEMD_WANTS:-}" >> /run/udev/qa-usb0-add.events
