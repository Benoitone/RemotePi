# RemotePi Board: configuration and clean shutdown on Raspberry Pi 3, 4 and 5

This repository replaces the MSL Digital tools that no longer run on current systems (the `configtool` utility shipped for Raspbian Buster / DietPi, and the shutdown scripts written for `/sys/class/gpio`).

| File | Purpose |
|---|---|
| `remotepi-config` | configures the board (LEDs, boot delay, power-on state, timer, factory reset, IR keys, backup/restore, self-check) |
| `scripts/irswitch.sh` | watches the board's shutdown signal and shuts the system down cleanly |
| `scripts/shutdown.sh` | tells the board to cut the power once the system has stopped |
| `scripts/autostart.sh` | starts `irswitch.sh` at LibreELEC startup |
| `test_remotepi_config.py` | automatic tests (simulated board) |

## Contents

1. [What is tested, what is not](#1-what-is-tested-what-is-not)
2. [Compatibility](#2-compatibility)
3. [How it works](#3-how-it-works)
4. [Installation on LibreELEC](#4-installation-on-libreelec)
5. [Installation on Raspberry Pi OS](#5-installation-on-raspberry-pi-os)
6. [Using remotepi-config](#6-using-remotepi-config)
7. [The settings in detail](#7-the-settings-in-detail)
8. [Checking that everything works](#8-checking-that-everything-works)
9. [Troubleshooting](#9-troubleshooting)
10. [Uninstalling](#10-uninstalling)
11. [Appendix: the board protocol](#11-appendix-the-board-protocol)
12. [License](#license)

---

## 1. What is tested, what is not

Let's be clear about the level of confidence:

| Item | Status |
|---|---|
| `remotepi-config` on **Pi 5 + LibreELEC** | **Tested on hardware**: full read of the configuration (firmware 2.0), write of the button LED value read back and verified, and a full `--check` run (report as expected, apart from a power-supply warning, see §9) |
| `remotepi-config --clear-ir`, `--set-ir`, `--backup`, `--restore` | **Not tested on hardware** (simulated board only) |
| `remotepi-config` on **Pi 3 / Pi 4** | **Not tested on hardware.** The code is written for it and checked by simulated tests (see §8.4), but has never been tried on a real board |
| `irswitch.sh` / `shutdown.sh` **version 1.3.0 of this repository** | **Tested on Pi 5 + LibreELEC**: repeated reboots, shutdown from Kodi, OFF/ON with the remote, reboot from Kodi. Also checked with fake `pinctrl`/`sleep`/`poweroff` (same call sequence as the original scripts) |
| Installation on **Raspberry Pi OS** (§5) | **Not tested**: procedure deduced from the documentation, including the systemd units |

The board's protocol was recovered by disassembling the original binary (V2.0.4), not from manufacturer documentation. These tools are neither provided nor endorsed by MSL Digital. **Always start with `remotepi-config -l`**, which only reads.

## 2. Compatibility

| | Pi 3 / Pi 4 | Pi 5 |
|---|---|---|
| Pin access (`remotepi-config`) | `/dev/gpiomem` (registers); fallback `--gpio pinctrl` | `pinctrl -p` only |
| UART mode of GPIO14/15 | `a0` | `a4` |
| Serial port | `/dev/serial0` (= `ttyAMA0` with `disable-bt`) | **`/dev/ttyAMA0`**; `serial0` points by default to the debug connector `ttyAMA10`, which must not be used |
| System setting | `enable_uart=1` + `dtoverlay=disable-bt` | `dtparam=uart0` |
| Shutdown scripts (`pinctrl`) | need a recent `pinctrl`: recent LibreELEC, Raspberry Pi OS Bookworm or later | same |

Other requirements:

- Python 3.7 or later, **with no package to install** (standard library only). LibreELEC ships it.
- Board firmware version **2.0**. Otherwise the tool refuses to write (`--force` at your own risk). Updating the board firmware is done with MSL Digital's tool (`mslfw20`), not with this one. According to MSL, the bootloader is protected: a failed flash does not make the board unusable and can be redone; if the board does not enter update mode, hold the button while plugging it in, or short the two small pads on the back of the board (orange LED = ready). That MSL tool only works on Pi 1-4.
- Raspberry Pi 1/2/Zero: the code also handles `/dev/gpiomem`, but there is no information about the board for these models.

## 3. How it works

The RemotePi board mounts on the 40-pin header. The pins used are GPIO14 (pin 8) and GPIO15 (pin 10), which carry the shutdown signals and, for configuration, the serial link; GPIO18 (pin 12) is used by the infrared receiver.

**In normal operation**

1. Press on the board's button (or on the OFF key of the learned remote): the board drives GPIO14 high.
2. `irswitch.sh` detects it, answers by also driving GPIO14 high, waits 3 s and runs `poweroff`.
3. The system shuts down and calls `shutdown.sh`, which sends a pulse sequence on GPIO15 (high 125 ms, low 200 ms, high 400 ms, low), drives GPIO14 high again and waits 4 s.
4. The board cuts the Pi's power.

**To configure the board (`remotepi-config`)**

1. `irswitch.sh` is paused (otherwise the UART, which idles high on GPIO14, would be taken for a shutdown order).
2. Wake-up pulses on GPIO15, then GPIO14/15 go back to their UART function.
3. Serial dialogue at 9600 baud: reading/writing the board's EEPROM.
4. GPIO14 set back to input with pull-down, `irswitch.sh` resumed.

The configuration is active immediately and kept in the board, even without power: you can then go back to any system, no reinstallation is needed.

## 4. Installation on LibreELEC

Valid for Pi 3, 4 and 5. First enable SSH in the LibreELEC settings (Settings → LibreELEC → Services). User `root`, default password `libreelec` (change it).

### 4.0 Installing the GPIO tools

The shutdown scripts, and `remotepi-config` on Pi 5, rely on `pinctrl`. On LibreELEC, install the **Raspberry Pi Tools** add-on (the GPIO tools, including `gpiod`) from the LibreELEC add-on repository; the author's Pi 5 setup needed it. Then check:

```sh
which pinctrl            # must print a path, e.g. /usr/bin/pinctrl
```

If `pinctrl` is still missing, `remotepi-config --check` reports it (ERROR on Pi 5).

### 4.1 Enabling the UART on the pins

`config.txt` is on the `/flash` partition, read-only by default:

```sh
mount -o remount,rw /flash
nano /flash/config.txt
```

Add, **depending on your model**, at the end of the file (in `nano`: arrow keys to move, then type the lines):

```
# Raspberry Pi 5
dtparam=uart0
# Raspberry Pi 5, optional (see below)
usb_max_current_enable=1

# Raspberry Pi 3 or 4
enable_uart=1
dtoverlay=disable-bt
```

**`usb_max_current_enable=1` (Pi 5 only, optional).** When the Pi 5 does not detect a 5 A supply, it limits the current available to the USB ports to 600 mA; this line raises the limit to 1.6 A. It is only useful if you have USB devices that need it, and it is not a fix for under-voltage: it does not make the supply stronger, so do not enable it if your supply cannot deliver the extra current. After a reboot, `vcgencmd get_config usb_max_current_enable` shows whether it is active.

To save and quit `nano`: `Ctrl+O`, `Enter`, then `Ctrl+X`. If `nano` is not available on your image, `vi` works the same way as usual.

Do **not** add `dtparam=uart0_console`: it would reserve the UART for a serial console.

`dtoverlay=disable-bt` disables the built-in Bluetooth (Pi 3/4) to give the real UART back to the pins. If you need Bluetooth, the alternative is `dtoverlay=miniuart-bt` (Bluetooth moves to the mini-UART), but that case is not tested here.

Then:

```sh
mount -o remount,ro /flash
reboot
```

After the reboot, check:

```sh
ls /dev/ttyAMA*          # Pi 5: ttyAMA0 AND ttyAMA10; Pi 3/4: ttyAMA0
ls -l /dev/serial0       # Pi 3/4: must point to ttyAMA0 (may not exist on LibreELEC: the tool then uses ttyAMA0)
```

On Pi 5, if only `/dev/ttyAMA10` appears, the `dtparam=uart0` line is not taken into account (check that it is not in a section that does not apply to your Pi).

### 4.2 Copying the tool

From your computer (adapt the IP address):

```sh
scp remotepi-config root@192.168.1.50:/storage/
scp scripts/irswitch.sh scripts/shutdown.sh scripts/autostart.sh root@192.168.1.50:/storage/.config/
```

On the Pi:

```sh
chmod +x /storage/remotepi-config /storage/.config/irswitch.sh /storage/.config/shutdown.sh /storage/.config/autostart.sh
```

If you already had a `/storage/.config/autostart.sh`, **do not overwrite it**: only add the line `/storage/.config/irswitch.sh &` to it (before any `exit 0`). The `iw wlan0 set power_save off` line in `autostart.sh` is a Wi-Fi setting unrelated to the board: remove it if you do not want it.

### 4.3 First test

```sh
cd /storage
./remotepi-config -l
```

See §8 for the expected output, then reboot so that `autostart.sh` starts `irswitch.sh`.

## 5. Installation on Raspberry Pi OS

**This section has not been tested on hardware.** It applies to Bookworm or later (`pinctrl` is part of the `raspi-utils` package).

### 5.1 Enabling the UART

```sh
sudo raspi-config nonint do_serial_cons 1   # no serial console
sudo raspi-config nonint do_serial_hw 0     # hardware UART enabled
```

Then in `/boot/firmware/config.txt` (`/boot/config.txt` before Bookworm):

```
# Pi 3 or 4
enable_uart=1
dtoverlay=disable-bt

# Pi 5
dtparam=uart0
# Pi 5, optional: see §4.1
usb_max_current_enable=1
```

Reboot and check as in §4.1. Your user must be in the `dialout` and `gpio` groups (the default user is); otherwise prefix the commands with `sudo`.

### 5.2 Installing the tool

```sh
sudo install -m 755 remotepi-config /usr/local/bin/remotepi-config
remotepi-config -l
```

### 5.3 Clean shutdown (equivalent of the LibreELEC scripts)

Copy the scripts:

```sh
sudo install -m 755 scripts/irswitch.sh scripts/shutdown.sh /usr/local/bin/
```

Watcher service, `/etc/systemd/system/remotepi-irswitch.service`:

```ini
[Unit]
Description=RemotePi Board: shutdown signal watcher

[Service]
ExecStart=/usr/local/bin/irswitch.sh
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Shutdown hook, `/usr/lib/systemd/system-shutdown/remotepi-shutdown` (make it executable):

```sh
#!/bin/sh
# $1 = poweroff, halt, reboot or kexec: only poweroff and halt cut the power
case "$1" in
    poweroff|halt) exec /usr/local/bin/shutdown.sh "$1" ;;
esac
```

```sh
sudo chmod +x /usr/lib/systemd/system-shutdown/remotepi-shutdown
sudo systemctl daemon-reload
sudo systemctl enable --now remotepi-irswitch.service
```

`remotepi-config` pauses any process whose command line contains `irswitch.sh`, which is the case here.

## 6. Using remotepi-config

```sh
./remotepi-config -l                  # show the configuration
./remotepi-config -b=10 -p=ON         # button LED 10 %, power on when power returns
./remotepi-config -g 0                # turn the green LED off (both syntaxes are accepted)
./remotepi-config -t=120 -d=30        # automatic power-on after 120 min, 30 s blinking
./remotepi-config -r=RESET            # factory settings (also clears the learned IR commands)
```

| Option | Purpose | Values (default) |
|---|---|---|
| `-l`, `--list` | show the configuration | |
| `-b`, `--buttonled` | intensity of the red button LED, in % | 0-50 (2) |
| `-g`, `--greenled` | intensity of the green LED, in % (the firmware ignores the least significant bit: 51 becomes 50) | 0-100 (100) |
| `-d`, `--bootdelay` | blink duration at startup, in s | 0-254 (75) |
| `-p`, `--poweronstate` | state when power returns | `ON` / `OFF` (OFF) |
| `-t`, `--powerontimer` | automatic power-on after x minutes of shutdown | 0-65534 (0 = disabled) |
| `--set-ir` | write the `on` or `off` IR command (restore, copy) | `on\|off=PROTOCOL:AH:AL:CH:CL` |
| `-c`, `--clear-ir` | clear the learned IR command for `on`, `off` or `all` (repeatable) | `on` / `off` / `all` |
| `--check` | check the hardware and software configuration: OK / INFO / WARNING / ERROR verdict and advice per point (read-only) | |
| `--backup` | save the 256 bytes of the EEPROM to a file (before any other change in the same command; never overwrites a file) | file name |
| `--restore` | put the EEPROM back to the state of a backup; cannot be combined with any other change | file name |
| `-r`, `--reset` | factory settings | exactly `RESET` |
| `-D`, `--device` | serial port to use | auto (see §2) |
| `--gpio` | `auto`, `gpiomem`, `pinctrl`, `none` | `auto` |
| `--attempts` | connection attempts to the board | 20 |
| `--keep-daemon` | do not pause `irswitch.sh` | |
| `--force` | continue despite a firmware other than 2.0 | |

Behaviors worth knowing:

- Several options can be combined. `-l` combined with changes **applies the changes first**, then shows the configuration.
- Every value written is **read back** for verification; on a mismatch, the tool stops with an error.
- No reboot is needed.
- Writes only concern the requested addresses.
- Exit code `0` if everything went well, `1` on error, `2` for an invalid option.
- A few dots `.` before `Success` are normal: the board takes a moment to answer after the wake-up.

**Never** combine `--keep-daemon` with a running `irswitch.sh`: during configuration GPIO14 is high, so the script would run `poweroff`.

## 7. The settings in detail

- **Button LED (`-b`)**: brightness of the red LED when the Pi is off (standby). `0` turns it off.
- **Green LED (`-g`)**: power indicator, lit when the board powers the Pi. `0` turns it off.
- **Boot delay (`-d`)**: the green LED blinks for this long at startup. During this period a shutdown is impossible (by button or remote), to avoid turning the Pi off before it has finished booting. Set it a bit above the real boot time of your system. To be safe, it should also cover the time `irswitch.sh` takes to start (see §9).
- **Power-on state (`-p`)**: by default (`OFF`), plugging power into the board does not start the Pi: you have to press the button. With `ON`, the Pi starts as soon as power is (re)connected, which suits a setup that must come back after a power cut.
- **Timer (`-t`)**: the board powers the Pi on x minutes after shutdown, every time, until it is disabled (`-t=0`). The countdown restarts from zero if power is unplugged. The board has no real-time clock: the duration is accurate to a few percent. In standby the board draws about 10 mA.
- **Reset (`-r=RESET`)**: restores all default settings **and clears the learned IR commands**. You will have to teach your remote again.

### Learning and clearing the remote's keys

**Learning** (done on the board, not with the tool): hold the board's button for about 10 seconds until the LED blinks; press the remote key that must **switch on** (the LED blinks once), then the one that must **switch off** (the LED blinks twice). With a single on/off key, press the same one twice. This procedure comes from user guides, not from the official documentation (unavailable): LED colors vary between sources. Check the result with `remotepi-config -l`.

If you use LIRC, remove the line that defines the power key from its configuration: the board handles it directly.

**Selective clearing** (`-c` / `--clear-ir`):

```sh
./remotepi-config -c on          # clear only the ON key
./remotepi-config -c off         # clear only the OFF key
./remotepi-config -c all         # clear both (same as -c on -c off)
./remotepi-config -c on -b=10    # can be combined with other settings
```

Only the ten memory cells of the board reserved for IR commands (addresses 1 to 10) are written to `FF`, the "not learned" value; all other settings stay intact. Check with `-l`: the cleared command must show `NOT SET`. Without a learned ON key, the remote can no longer switch the Pi on; the board's button still works. `-c` cannot be combined with `-r=RESET`, which already clears everything.

**Saving and restoring, writing new values** (`--set-ir`):

```sh
./remotepi-config -l                                   # at the end: a "To restore..." line to copy
./remotepi-config --set-ir on=KASEIKYO:32:2:143:32     # write the ON key
./remotepi-config --set-ir off=5:32:2:143:32           # the protocol can be a number (1-40)
./remotepi-config --set-ir on=NEC:0:7:0:12 --set-ir off=NEC:0:7:0:13
```

Format: `protocol:address high:address low:command high:command low`. The protocol is a name shown by `-l` (upper or lower case; `_` accepted instead of a space, as in `BANG_OLUFSON`) or a number from 1 to 40; the four other values range from 0 to 255. Each key can only be given once, and `--set-ir` cannot be combined with `-r=RESET`, nor with `--clear-ir` on the same key. Values are read back after writing.

Values from a remote that the board did not learn itself (external IRMP decoder, etc.) may not be interpreted by the firmware the way you expect: the only possible check is to try the remote, with the Pi off then on. For a first try, rewrite exactly the values that `-l` shows, check that nothing changes and that the remote responds, then move on to your own values.

**These functions have not been tried on a real board.** However, reading the code of firmware 2.0 (image embedded in the `mslfw20` utility) confirms that: the `14 14` command (reset) fills the EEPROM with `FF` bytes, so `FF` really is the factory state; the firmware treats no IR cell specially and simply compares the received frame with the five stored bytes, so a protocol of `FF` matches no remote; learning writes exactly addresses 1-5 (ON) then 6-10 (OFF). At worst, learn again or use `-r=RESET`.

### Saving and restoring the whole board

```sh
./remotepi-config --backup /storage/remotepi-eeprom.json      # read and save the 256 bytes
./remotepi-config --backup /storage/before.json -r=RESET      # save THEN reset
./remotepi-config --restore /storage/remotepi-eeprom.json -l  # put the board back as in the backup
```

The backup contains all settings **and** the learned IR keys, with a checksum. `--restore` refuses a tampered file or one coming from another firmware (unless `--force`), only writes the bytes that differ and reads each of them back. Keep a copy before a `-r=RESET`, a `--clear-ir` or any firmware flash: it is not known whether the original bootloader preserves the EEPROM. On LibreELEC, preferably write under `/storage`, which survives updates.

**Not tried on a real board.** Reading the 256 addresses only uses the `0A` command already proven by `-l`.

## 8. Checking that everything works

### 8.1 Reading the configuration

```
$ ./remotepi-config -l
Trying to establish communication...Success
RemotePi Board firmware version : 2.0
Current RemotePi Board configuration :
Learned IR Commands :
  ON command :
    Protocol : KASEIKYO
    ...
Pushbutton illumination intensity : 2 %
Green power indicator LED intensity : 100 %
Boot delay : 75 seconds
Power-on state : OFF
Auto power-on timer : DISABLED
Successfully completed.
```

Wait until the board's green LED has stopped blinking (end of the boot delay) before running the tool.

### 8.1 bis Automatic check (`--check`)

```sh
./remotepi-config --check
```

`--check` first prints the "Connection" block and the "Diagnostics" block (raw information), then the verdicts. `-l` only prints the board's configuration, as in the original versions.

```
Connection used by this tool:
Raspberry Pi: Raspberry Pi 5 Model B Rev 1.0
Serial port: /dev/ttyAMA0 (9600 baud, 8N1) [auto-detected]
GPIO access: pinctrl (/usr/bin/pinctrl; UART function = a4)
Pins: GPIO14 = TXD (header pin 8), GPIO15 = RXD (pin 10)
          GPIO15 receives the wake-up pulses before configuration;
          GPIO14 is set back to input at the end (like the original tool)
irswitch.sh: irswitch.sh (process 812) paused during configuration, resumed at the end

Diagnostics:
Tool            : remotepi-config 1.9.0, Python 3.11.2
System          : LibreELEC (community): nightly-20261124, kernel 6.12.x (aarch64)
User            : root (uid 0)
Serial port     : /dev/ttyAMA0 ; read yes, write yes
Ports present   : /dev/ttyAMA0 /dev/ttyAMA10 /dev/serial0
Serial console  : none on the kernel command line
config.txt      : /flash/config.txt: dtparam=uart0
GPIO14 (TXD)    : 14: a4 pn | hi // GPIO14 = UART0_TXD
GPIO15 (RXD)    : 15: a4 pu | hi // GPIO15 = UART0_RXD
Link            : connected after 1 attempt(s), 0.4 s (max 20)
Bootloader      : version 1
Echo test       : OK (0x5A echoed back)
```

`--check` starts with the "Connection" block: Pi model, serial port (and whether it was auto-detected or forced by `-D`), GPIO access method, pins, and the state of `irswitch.sh` (paused, left running with `--keep-daemon`, or absent). It helps diagnose a wrong port or an `irswitch.sh` that did not start.

The "Diagnostics" block is **read-only** and never makes `--check` fail: an unreadable line shows "unavailable". It reports:

- **Tool and system**: versions, kernel, root or not.
- **Serial port**: link target (`serial0 -> ttyAMA10`, for example), permissions, ports present; a warning appears if the port is `ttyAMA10` on Pi 5.
- **Serial console**: flagged "ACTIVE" only if the kernel opens it on the port used by the tool.
- **config.txt**: active UART lines (`enable_uart`, `dtparam=uart0`, `dtoverlay=disable-bt`...), searched in `/flash`, `/boot/firmware` then `/boot`.
- **GPIO14 / GPIO15**: actual function of the pins (ALT0 / a4 expected during the link).
- **Link**: number of connection attempts and duration; bootloader version; echo test (`0x5A` must come back unchanged).

The values in the example above are illustrative, not read from your board.

Each point gets a verdict: **ERROR** (the link will not work), **WARNING** (risk of malfunction), **INFO** or **OK**. Errors are listed first, each with the matching advice, then a summary; the exit code is 1 if there is at least one error. The option changes nothing on the board and can be combined with `-l`. Even if the board does not answer, the report is printed with the system checks.

| Point checked | What is verified |
|---|---|
| Boot | the Pi has been up longer than the board's delay (+ 15 s), otherwise the board is still blinking and may not answer |
| Serial port | exists, read/write permissions, and is not the Pi 5's debug `ttyAMA10` |
| Serial console | the kernel does not use the board's port (`console=serial0`...) |
| Port in use | no other process has this port open (getty, Bluetooth service...) |
| UART type | Pi 3/4: PL011 (`ttyAMA0`) rather than mini-UART (`ttyS0`); `config.txt` modified since last boot; `dtparam=uart0` present on Pi 5 |
| Scripts | `irswitch.sh` runs as a single instance and was not left stopped (SIGSTOP), `irswitch.sh`/`shutdown.sh` executable, `autostart.sh` starts `irswitch.sh` |
| GPIO14 | level read **before** the tool intervenes: high at rest while `irswitch.sh` runs = shutdown order seen by the script |
| Python modules | the 15 required standard-library modules can be imported (see below) |
| Programs | `pinctrl` (**ERROR** if missing on Pi 5), `poweroff` (needed by `irswitch.sh`), `vcgencmd` (optional), and `sleep`, which must accept fractions of a second (`sleep 0.125` in `shutdown.sh`) |
| Power supply | `vcgencmd get_throttled`: under-voltage or throttling (skipped if `vcgencmd` is absent) |
| Link | 5 echoes of different bytes (never `FF`, which is the exit command) and response time |
| EEPROM | ON/OFF keys learned or not, unknown protocol, ON = OFF (toggle), LED out of range, unexpected power-on state |

**Tool startup.** Before anything else, `remotepi-config` checks that it has Python 3.7 or later and its modules (`termios`, `mmap`, `ctypes`, `zlib`, `json`...). If any is missing, it prints "remotepi-config cannot start" with the module name, instead of a raw traceback, and exits with code 1. A minimal Python (some embedded images) may not provide the C-written modules. `test_remotepi_config.py` does the same check for its own modules (`pty`, `unittest.mock`, `threading`...): a failure at that stage says nothing about the board.

Scripts are searched in `/storage/.config` (LibreELEC) and in the folder of the running `irswitch.sh`. What the software cannot see: board properly seated on the pins, board power supply, IR receiver, remote battery, LEDs.

**Partly tried on a real board**: `--check` ran on a Pi 5 + LibreELEC. The verdicts were otherwise checked on the simulated board and by unit tests. If a verdict looks wrong to you, open an issue with the output.

### 8.2 Reversible write test

```sh
./remotepi-config -b=5 -l      # must show 5 % and "1 value(s) written and verified"
./remotepi-config -b=2         # back to the original value
```

### 8.3 Clean shutdown test

1. `ps | grep irswitch`: `irswitch.sh` must be running.
2. **Board button**: the system shuts down, then the board cuts the power.
3. **Shutdown from the interface** (Kodi, `poweroff`): same result, `shutdown.sh` does the work.
4. **Reboot** from the interface: the Pi restarts **without** the board cutting the power.
5. After a complete shutdown, pressing the board's button powers the Pi on.

Also check that no unexpected shutdown happens at startup, after enabling the UART (see §9).

### 8.4 Automatic tests

```sh
python3 test_remotepi_config.py
```

The 80 tests use a board simulated on a pseudo-terminal and a fake `pinctrl`. **They check the consistency of the code, not compatibility with a real board**, because the emulator is written from the same analysis of the original binary.

## 9. Troubleshooting

| Symptom | Probable cause | What to do |
|---|---|---|
| `Failed to open serial port ... No such file or directory` | UART on the pins not enabled | §4.1 / §5.1. The tool lists the ports present |
| On Pi 5, only `ttyAMA10` exists | `dtparam=uart0` missing or ignored | add it in the right section of `config.txt` and reboot. Never use `ttyAMA10` |
| `Permission denied` on the port or `/dev/gpiomem` | user not in the `dialout`/`gpio` groups | `sudo`, or add the user to the groups |
| `No response from RemotePi Board.` | board not powered through its micro-USB, badly seated, wrong port, serial console still active, board boot delay not over | check the mounting and the power, `--device /dev/ttyAMA0`, wait for the green blinking to end, retry |
| On Pi 3/4, still no answer | `serial0` points to the mini-UART (`ttyS0`) | add `dtoverlay=disable-bt` and reboot; check `ls -l /dev/serial0` |
| `No GPIO access available` | neither `/dev/gpiomem` nor `pinctrl` | install `raspi-utils` (Raspberry Pi OS) or use `--gpio none` if you drive the pins yourself |
| `pinctrl failed` | old `pinctrl` or insufficient permissions | `sudo`, or update the system. The tool falls back to the syntax without `-p` by itself |
| `This tool only supports firmware V2.0` | different board firmware | update the board with MSL Digital's tool; `--force` at your own risk |
| `Verification failed at address ...` | write refused or disturbed | retry; if it persists, check the board's power supply |
| The Pi **shuts down by itself** during configuration | `irswitch.sh` not paused | do not use `--keep-daemon`; check that the script has `irswitch.sh` in its name or command line |
| The Pi shuts down by itself **at startup** | hypothesis, not observed: `irswitch.sh` starts too late while GPIO14, the UART TX, has been high since the kernel | increase the board's boot delay (`-d`), or start `irswitch.sh` earlier |
| The button does not shut the Pi down | `irswitch.sh` is not running | `ps \| grep irswitch`, `pinctrl -p get GPIO14`, journal (`journalctl -t irswitch`) |
| The Pi stops but the board does not cut the power | `shutdown.sh` not run or not executable; fractional `sleep` not supported | `chmod +x`, test `time sleep 0.2`: it must last 0.2 s, not fail |
| The Pi reboots then the board cuts the power | `shutdown.sh` called with `reboot` but handled wrongly | check the line `[ "$1" = "reboot" ] && exit 0` |
| `get_throttled` shows `0x50000` (under-voltage and throttling since boot) only when the Pi is powered **through the board** | power drop in the board's power path, or a supply that is too weak | see the note below |

**Note on the power path (one observed setup, not a general rule).** On one Pi 5 + LibreELEC setup powered by a 5.1 V / 3 A supply, `vcgencmd pmic_read_adc | grep EXT5V` read 4.94 V at idle when the supply went through the board, against 5.09 V with the supply plugged directly into the Pi. `get_throttled` showed `0x50000` only through the board and `0x0` when plugged directly. On the same setup, after a hard power cut with the Pi running, the board's LED turned green but the Pi stayed in its red-LED state and did not boot (a brief press on the board then ran its shutdown sequence). The cause was not established: the connector or cable feeding the board, or the board's own power switch, are suspects, and the board was designed for earlier Pi models that draw less current at startup. To locate the drop, measure the 5 V at the board's input pads and at the Pi while it runs, and try a shorter or thicker cable to the board. MSL Digital are the ones who can state the board's current limit. Powering the Pi directly is not a workaround: the board can then no longer cut its power, so the remote's OFF only halts the system.

## 10. Uninstalling

LibreELEC:

```sh
rm /storage/remotepi-config /storage/.config/irswitch.sh /storage/.config/shutdown.sh
# remove the irswitch.sh line from /storage/.config/autostart.sh (or delete the file if it has no other content)
```

Remove the `dtparam=uart0` / `enable_uart=1` / `dtoverlay=disable-bt` lines from `config.txt` if you no longer need them.

Raspberry Pi OS:

```sh
sudo systemctl disable --now remotepi-irswitch.service
sudo rm /etc/systemd/system/remotepi-irswitch.service /usr/lib/systemd/system-shutdown/remotepi-shutdown
sudo rm /usr/local/bin/remotepi-config /usr/local/bin/irswitch.sh /usr/local/bin/shutdown.sh
```

The configuration stays stored in the board; `-r=RESET` resets it if needed before uninstalling.

## 11. Appendix: the board protocol

Serial 9600 baud, 8N1, one byte at a time with 1 ms spacing.

**Wake-up (before connecting).** GPIO15 as output: high 125 ms, then low / high / low / high / low in 200 ms steps. GPIO14 and GPIO15 then go back to their UART function (`ALT0` on Pi 3/4, `a4` on Pi 5).

| Command | Bytes | Response |
|---|---|---|
| Enter configuration mode | `95 A6 B7` | `4B` (200 ms) |
| Firmware version | `02` | 1 byte |
| Bootloader version | `01` | 1 byte |
| Echo | `05` byte | the byte |
| EEPROM read | `0A` address | 1 byte (500 ms) |
| EEPROM write | `0B` address value | `4B` |
| Factory settings | `14 14` | `4B` (up to 5 s) |
| Exit | `FF` | `4B` |

**EEPROM map** (`FF` = default value)

| Address | Content |
|---|---|
| `0x01`-`0x05` | ON IR command: protocol, address high/low, command high/low |
| `0x06`-`0x0A` | OFF IR command, same format |
| `0x14` | power-on state (`00` = ON, `FF` = OFF) |
| `0x15` | button LED, in % |
| `0x16`-`0x17` | timer in minutes, 16 bits (`FFFF` = disabled) |
| `0x18` | boot delay, in s |
| `0x19` | green LED, in % |

IR protocol numbers follow the IRMP table (1 SIRCS, 2 NEC, 3 SAMSUNG, 4 MATSUSHITA, 5 KASEIKYO, 7 RC5, 9 RC6, etc.).

## License

MIT, see [LICENSE](LICENSE). This project is not affiliated with MSL Digital; "RemotePi" is their product name.
