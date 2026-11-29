#!/bin/bash
# irswitch.sh - cleanly shuts the system down when the RemotePi Board asks for it
# (board button or OFF key of the remote). Raspberry Pi 5 / LibreELEC.
#
# Version: 1.3.0
#
# Changelog:
# 1.3.0 2026-11-24
# - the script exits after poweroff (instead of calling poweroff again in a loop)
# - pin() and log() functions; trace in the system journal when available
# - check that pinctrl is present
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

# GPIO that receives the shutdown signal from the board (high level = shutdown requested)
PIN_SHUTDOWN=GPIO14

# pinctrl restricted to the 40-pin header pins
pin() { "$PINCTRL" -p "$@"; }
log() { logger -t irswitch "$*" 2>/dev/null; }

if [ ! -x "$PINCTRL" ]; then
    log "pinctrl not found ($PINCTRL), cannot watch the signal"
    exit 1
fi

# GPIO14 as input, pull-down
pin set "$PIN_SHUTDOWN" ip pd

while true; do
    sleep 1
    # 5th field of the "pinctrl get" output: hi or lo
    level=$(pin get "$PIN_SHUTDOWN" | awk '{ print $5 }')
    if [ "$level" = "hi" ]; then
        log "shutdown signal received from the RemotePi Board"
        # GPIO14 as output, high, no pull: acknowledges the shutdown to the board
        pin set "$PIN_SHUTDOWN" op dh pn
        sleep 3
        poweroff
        exit 0
    fi
done
