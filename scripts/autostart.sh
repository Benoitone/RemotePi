#!/bin/bash
# Run at LibreELEC startup.

# Watch the RemotePi Board shutdown signal
/storage/.config/irswitch.sh &

iw wlan0 set power_save off
