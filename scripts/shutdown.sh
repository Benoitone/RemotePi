#!/bin/bash
# shutdown.sh - run by LibreELEC at shutdown ($1 = poweroff, halt or reboot).
# Tells the RemotePi Board to cut the power once the system has stopped.
# Raspberry Pi 5 / LibreELEC.
#
# Version: 1.3.0
#
# Changelog:
# 1.3.0 2026-11-24
# - immediate exit on reboot; pin() function; durations grouped together
# 1.2.0 2024-04-17
# - version information added
# - migrated from deprecated usleep to sleep command
# 1.1.0 2024-04-16
# - restricted the pinctrl usage to the 40-pin header
# - use a more specific pin naming to prevent usage of the wrong pin
# 1.0.1 2024-04-15
# - pull-up/down setting added
# 1.0.0 2024-04-15
# - migrated to pinctrl
# - code comments added

PINCTRL="${PINCTRL:-/usr/bin/pinctrl}"

PIN_TO_BOARD=GPIO15   # shutdown sequence sent to the board
PIN_FEEDBACK=GPIO14   # status feedback to the board (irswitch.sh has already exited)

pin() { "$PINCTRL" -p "$@"; }

# Do not cut the power on a simple reboot
[ "$1" = "reboot" ] && exit 0

# Shutdown sequence on GPIO15: high 125 ms, low 200 ms, high 400 ms, low
pin set "$PIN_TO_BOARD" op dh pn
sleep 0.125
pin set "$PIN_TO_BOARD" dl
sleep 0.2
pin set "$PIN_TO_BOARD" dh
sleep 0.4
pin set "$PIN_TO_BOARD" dl

# GPIO14 high: acknowledges the shutdown to the board, then give it time to cut the power
pin set "$PIN_FEEDBACK" op dh pn
sleep 4
