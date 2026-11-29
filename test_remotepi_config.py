#!/usr/bin/env python3
"""Tests for remotepi-config against a board simulated on a pseudo-terminal.

WARNING: the emulator is written from the same analysis of the binary as the tool.
These tests prove the internal consistency of the code (options, addresses, values,
byte sequences), not compatibility with a real board.
"""
import sys

_TEST_MODULES = ("contextlib", "importlib.machinery", "importlib.util", "io", "os", "pty", "select",
                 "shutil", "stat", "tempfile", "threading", "unittest", "unittest.mock")
_missing = []
for _m in _TEST_MODULES:
    try:
        __import__(_m)
    except ImportError as _e:
        _missing.append("%s (%s)" % (_m, _e))
if _missing:
    sys.stderr.write("The tests cannot start, missing modules: %s\n"
                     "This is not a defect of the board or of the tool: this Python lacks some modules.\n"
                     % ", ".join(_missing))
    sys.exit(1)

import contextlib
import importlib.machinery
import importlib.util
import io
import os
import pty
import select
import shutil
import stat
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader("rpc", os.path.join(HERE, "remotepi-config"))
_spec = importlib.util.spec_from_loader("rpc", _loader)
rpc = importlib.util.module_from_spec(_spec)
_loader.exec_module(rpc)


class FakeBoard(threading.Thread):
    """Simulated RemotePi board (firmware 2)."""

    def __init__(self, firmware=2, respond=True):
        super().__init__(daemon=True)
        self.master, slave = pty.openpty()
        self.path = os.ttyname(slave)
        self._slave = slave                       # keeps the slave side open
        self.eeprom = {a: 0xFF for a in range(256)}
        self.firmware = firmware
        self.respond = respond
        self.in_config = False
        self.log = []
        self._stop = False

    def _rx(self, timeout=2.0):
        r, _, _ = select.select([self.master], [], [], timeout)
        return os.read(self.master, 1)[0] if r else None

    def _tx(self, *bs):
        os.write(self.master, bytes(bs))

    def run(self):
        window = []
        while not self._stop:
            b = self._rx(0.05)
            if b is None:
                continue
            if not self.respond:
                continue
            if not self.in_config:
                window = (window + [b])[-3:]
                if window == [0x95, 0xA6, 0xB7]:
                    self.in_config = True
                    window = []
                    self._tx(0x4B)
                continue
            self.log.append(b)
            if b == 0x01:
                self._tx(1)
            elif b == 0x02:
                self._tx(self.firmware)
            elif b == 0x05:
                self._tx(self._rx())
            elif b == 0x0A:
                self._tx(self.eeprom[self._rx()])
            elif b == 0x0B:
                a, v = self._rx(), self._rx()
                self.eeprom[a] = v
                self._tx(0x4B)
            elif b == 0x14:
                if self._rx() == 0x14:
                    self.eeprom = {a: 0xFF for a in range(256)}
                    self._tx(0x4B)
            elif b == 0xFF:
                self.in_config = False
                self._tx(0x4B)

    def stop(self):
        self._stop = True
        self.join(1)
        os.close(self.master)
        os.close(self._slave)


def run_tool(board, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = rpc.main(["--gpio", "none", "--keep-daemon", "--attempts", "3",
                           "--device", board.path, *argv])
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


class Tests(unittest.TestCase):
    def setUp(self):
        self.b = FakeBoard()
        self.b.start()

    def tearDown(self):
        self.b.stop()

    def test_list_defaults(self):
        rc, out, _ = run_tool(self.b, "-l")
        self.assertEqual(rc, 0)
        self.assertIn("ON command : NOT SET", out)
        self.assertIn("OFF command : NOT SET", out)
        self.assertIn("Pushbutton illumination intensity : 2 %", out)
        self.assertIn("Green power indicator LED intensity : 100 %", out)
        self.assertIn("Boot delay : 75 seconds", out)
        self.assertIn("Power-on state : OFF", out)
        self.assertIn("Auto power-on timer : DISABLED", out)
        self.assertIn("firmware version : 2.0", out)
        self.assertFalse(self.b.in_config, "the board must have left configuration mode")

    def test_list_learned_commands(self):
        self.b.eeprom.update({1: 2, 2: 0, 3: 7, 4: 0, 5: 12,       # NEC
                              6: 7, 7: 1, 8: 2, 9: 3, 10: 4})      # RC5
        _, out, _ = run_tool(self.b, "--list")
        self.assertIn("Protocol : NEC", out)
        self.assertIn("Protocol : RC5", out)
        self.assertIn("Address Low  : 7", out)
        self.assertIn("Command Low  : 12", out)

    def test_write_all_options_original_syntax(self):
        rc, out, _ = run_tool(self.b, "-b=10", "-g=50", "-d=20", "-p=ON", "-t=300")
        self.assertEqual(rc, 0, out)
        e = self.b.eeprom
        self.assertEqual(e[0x15], 10)
        self.assertEqual(e[0x19], 50)
        self.assertEqual(e[0x18], 20)
        self.assertEqual(e[0x14], 0x00)
        self.assertEqual((e[0x16], e[0x17]), (300 >> 8, 300 & 0xFF))

    def test_write_long_options_and_list_after(self):
        rc, out, _ = run_tool(self.b, "--buttonled=0", "--poweronstate=on", "--list")
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom[0x15], 0)
        self.assertIn("Pushbutton illumination intensity : 0 %", out)
        self.assertIn("Power-on state : ON", out)

    def test_timer_zero_disables_and_poweroff_state(self):
        run_tool(self.b, "-t", "45", "-p", "ON")
        rc, out, _ = run_tool(self.b, "-t", "0", "-p", "OFF", "-l")
        self.assertEqual(rc, 0)
        self.assertEqual((self.b.eeprom[0x16], self.b.eeprom[0x17]), (0xFF, 0xFF))
        self.assertEqual(self.b.eeprom[0x14], 0xFF)
        self.assertIn("DISABLED", out)

    def test_only_requested_addresses_written(self):
        before = dict(self.b.eeprom)
        run_tool(self.b, "-g", "30")
        changed = {a for a in before if before[a] != self.b.eeprom[a]}
        self.assertEqual(changed, {0x19})

    def test_reset(self):
        self.b.eeprom[0x15] = 9
        self.b.eeprom[1] = 2
        rc, _, _ = run_tool(self.b, "-r=RESET")
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom[0x15], 0xFF)
        self.assertEqual(self.b.eeprom[1], 0xFF)

    def test_reset_requires_exact_word(self):
        self.b.eeprom[0x15] = 9
        rc, _, err = run_tool(self.b, "-r=reset")
        self.assertEqual(rc, 2)
        self.assertEqual(self.b.eeprom[0x15], 9)

    def test_range_validation_touches_nothing(self):
        for args in (["-b", "51"], ["-g", "101"], ["-d", "255"], ["-t", "65535"],
                     ["-p", "MAYBE"], ["-b", "x"]):
            rc, _, _ = run_tool(self.b, *args)
            self.assertEqual(rc, 2, args)
        self.assertEqual(self.b.log, [])

    def test_no_option_prints_usage(self):
        rc, out, _ = run_tool(self.b)
        self.assertEqual(rc, 0)
        self.assertIn("Usage: remotepi-config", out)
        self.assertEqual(self.b.log, [])

    def test_unsupported_firmware_refused(self):
        self.b.firmware = 3
        rc, _, err = run_tool(self.b, "-b", "5")
        self.assertEqual(rc, 1)
        self.assertEqual(self.b.eeprom[0x15], 0xFF)
        self.assertIn("firmware V2.0", err)

    def test_unsupported_firmware_force(self):
        self.b.firmware = 3
        rc, _, _ = run_tool(self.b, "--force", "-b", "5")
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom[0x15], 5)


class ClearIr(unittest.TestCase):
    def setUp(self):
        self.b = FakeBoard()
        self.b.eeprom.update({1: 2, 2: 0, 3: 7, 4: 0, 5: 12,       # ON  = NEC
                              6: 7, 7: 1, 8: 2, 9: 3, 10: 4,       # OFF = RC5
                              0x15: 9, 0x19: 40, 0x14: 0})
        self.b.start()

    def tearDown(self):
        self.b.stop()

    def _slot(self, base):
        return [self.b.eeprom[base + i] for i in range(5)]

    def test_clear_on_only(self):
        rc, out, _ = run_tool(self.b, "--clear-ir", "on", "-l")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1), [0xFF] * 5)
        self.assertEqual(self._slot(6), [7, 1, 2, 3, 4])
        self.assertIn("ON command : NOT SET", out)
        self.assertIn("Protocol : RC5", out)
        self.assertIn("IR command cleared: ON.", out)

    def test_clear_off_only(self):
        rc, out, _ = run_tool(self.b, "-c", "off", "-l")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(6), [0xFF] * 5)
        self.assertEqual(self._slot(1), [2, 0, 7, 0, 12])
        self.assertIn("OFF command : NOT SET", out)
        self.assertIn("Protocol : NEC", out)

    def test_clear_all(self):
        rc, out, _ = run_tool(self.b, "--clear-ir=all", "-l")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1) + self._slot(6), [0xFF] * 10)
        self.assertIn("IR command cleared: ON and OFF.", out)

    def test_clear_repeated_option_means_both(self):
        run_tool(self.b, "-c", "on", "-c", "off")
        self.assertEqual(self._slot(1) + self._slot(6), [0xFF] * 10)

    def test_case_insensitive(self):
        rc, _, _ = run_tool(self.b, "-c", "ON")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1), [0xFF] * 5)

    def test_other_settings_untouched(self):
        before = {a: v for a, v in self.b.eeprom.items() if not 1 <= a <= 10}
        run_tool(self.b, "-c", "all")
        after = {a: v for a, v in self.b.eeprom.items() if not 1 <= a <= 10}
        self.assertEqual(before, after)

    def test_combined_with_other_write(self):
        rc, _, _ = run_tool(self.b, "-c", "on", "-b", "20")
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom[0x15], 20)
        self.assertEqual(self._slot(1), [0xFF] * 5)
        self.assertEqual(self._slot(6), [7, 1, 2, 3, 4])

    def test_invalid_value_and_reset_conflict_touch_nothing(self):
        for args in (["-c", "both"], ["-c", "on", "-r=RESET"]):
            rc, _, _ = run_tool(self.b, *args)
            self.assertEqual(rc, 2, args)
        self.assertEqual(self.b.log, [])
        self.assertEqual(self._slot(1), [2, 0, 7, 0, 12])


class SetIr(unittest.TestCase):
    def setUp(self):
        self.b = FakeBoard()
        self.b.eeprom.update({0x15: 9, 0x19: 40, 0x14: 0})
        self.b.start()

    def tearDown(self):
        self.b.stop()

    def _slot(self, base):
        return [self.b.eeprom[base + i] for i in range(5)]

    def test_set_with_name(self):
        rc, out, _ = run_tool(self.b, "--set-ir", "on=KASEIKYO:32:2:143:32", "-l")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1), [5, 32, 2, 143, 32])
        self.assertIn("Protocol : KASEIKYO", out)
        self.assertIn("IR command ON written: KASEIKYO:32:2:143:32.", out)

    def test_set_with_number_and_lowercase_name(self):
        run_tool(self.b, "--set-ir=off=2:0:7:0:12")
        self.assertEqual(self._slot(6), [2, 0, 7, 0, 12])
        run_tool(self.b, "--set-ir", "ON=rc5:1:2:3:4")
        self.assertEqual(self._slot(1), [7, 1, 2, 3, 4])

    def test_set_both_and_other_settings_untouched(self):
        before = {a: v for a, v in self.b.eeprom.items() if not 1 <= a <= 10}
        rc, _, _ = run_tool(self.b, "--set-ir", "on=NEC:0:7:0:12", "--set-ir", "off=NEC:0:7:0:13")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1), [2, 0, 7, 0, 12])
        self.assertEqual(self._slot(6), [2, 0, 7, 0, 13])
        self.assertEqual(before, {a: v for a, v in self.b.eeprom.items() if not 1 <= a <= 10})

    def test_set_one_slot_leaves_the_other(self):
        self.b.eeprom.update({6: 7, 7: 1, 8: 2, 9: 3, 10: 4})
        run_tool(self.b, "--set-ir", "on=NEC:1:1:1:1")
        self.assertEqual(self._slot(6), [7, 1, 2, 3, 4])

    def test_set_combined_with_other_write_and_clear_other_slot(self):
        rc, _, _ = run_tool(self.b, "--set-ir", "on=NEC:1:2:3:4", "-c", "off", "-b", "12")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1), [2, 1, 2, 3, 4])
        self.assertEqual(self._slot(6), [0xFF] * 5)
        self.assertEqual(self.b.eeprom[0x15], 12)

    def test_backup_line_round_trip(self):
        self.b.eeprom.update({1: 5, 2: 32, 3: 2, 4: 143, 5: 32, 6: 7, 7: 1, 8: 2, 9: 3, 10: 4})
        snapshot = dict(self.b.eeprom)
        _, out, _ = run_tool(self.b, "-l")
        line = next(l for l in out.splitlines() if l.startswith("To restore"))
        self.assertIn("--set-ir on=KASEIKYO:32:2:143:32", line)
        self.assertIn("--set-ir off=RC5:1:2:3:4", line)
        run_tool(self.b, "-c", "all")
        self.assertEqual(self._slot(1), [0xFF] * 5)
        args = line.split("remotepi-config ", 1)[1].split()
        rc, _, _ = run_tool(self.b, *args)
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom, snapshot)

    def test_name_with_space_uses_number_in_backup(self):
        self.assertEqual(rpc.PROTOCOLS[14], "BANG OLUFSON")
        self.b.eeprom.update({1: 14, 2: 1, 3: 2, 4: 3, 5: 4})
        _, out, _ = run_tool(self.b, "-l")
        self.assertIn("Protocol : BANG OLUFSON", out)
        self.assertIn("--set-ir on=14:1:2:3:4", out)
        run_tool(self.b, "-c", "all")
        run_tool(self.b, "--set-ir", "on=14:1:2:3:4")
        self.assertEqual(self._slot(1), [14, 1, 2, 3, 4])
        run_tool(self.b, "--set-ir", "off=bang_olufson:9:9:9:9")
        self.assertEqual(self._slot(6), [14, 9, 9, 9, 9])

    def test_no_backup_line_when_nothing_learned(self):
        _, out, _ = run_tool(self.b, "-l")
        self.assertNotIn("To restore", out)

    def test_invalid_input_touches_nothing(self):
        bad = (["--set-ir", "on=NEC:1:2:3"],                    # 4 champs
               ["--set-ir", "on=NEC:1:2:3:4:5"],                # 6 champs
               ["--set-ir", "on=NEC:1:2:3:256"],                # hors limites
               ["--set-ir", "on=NEC:-1:2:3:4"],
               ["--set-ir", "on=NOPE:1:2:3:4"],                 # protocole inconnu
               ["--set-ir", "on=0:1:2:3:4"],                    # 0 = not defined
               ["--set-ir", "on=41:1:2:3:4"],                   # number too large
               ["--set-ir", "on=NOT DEFINED:1:2:3:4"],
               ["--set-ir", "middle=NEC:1:2:3:4"],              # unknown key
               ["--set-ir", "NEC:1:2:3:4"],                     # missing key
               ["--set-ir", "on=NEC:1:2:3:4", "--set-ir", "on=NEC:5:6:7:8"],   # doublon
               ["--set-ir", "on=NEC:1:2:3:4", "-c", "on"],      # same key
               ["--set-ir", "on=NEC:1:2:3:4", "-c", "all"],
               ["--set-ir", "on=NEC:1:2:3:4", "-r=RESET"])
        for args in bad:
            rc, _, _ = run_tool(self.b, *args)
            self.assertEqual(rc, 2, args)
        self.assertEqual(self.b.log, [])
        self.assertEqual(self._slot(1), [0xFF] * 5)

    def test_numbers_39_and_40_accepted(self):
        rc, _, _ = run_tool(self.b, "--set-ir", "on=40:1:2:3:4")
        self.assertEqual(rc, 0)
        self.assertEqual(self._slot(1), [40, 1, 2, 3, 4])


class NoBoard(unittest.TestCase):
    def test_no_response(self):
        b = FakeBoard(respond=False)
        b.start()
        try:
            rc, _, err = run_tool(b, "-l")
        finally:
            b.stop()
        self.assertEqual(rc, 1)
        self.assertIn("No response from RemotePi Board", err)

    def test_missing_device(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rpc.main(["--gpio", "none", "--keep-daemon", "-D", "/dev/nonexistent", "-l"])
        self.assertEqual(rc, 1)
        self.assertIn("Failed to open serial port", err.getvalue())


class Pi5(unittest.TestCase):
    """Raspberry Pi 5: GPIO access only through 'pinctrl -p', UART in a4."""

    def _fake_pinctrl(self, reject_p=False):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.log = os.path.join(d, "calls.log")
        path = os.path.join(d, "pinctrl")
        with open(path, "w") as f:
            f.write("#!/bin/sh\n")
            if reject_p:
                f.write('[ "$1" = "-p" ] && exit 1\n')
            f.write('echo "$@" >> %s\n' % self.log)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        env = mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def _calls(self):
        with open(self.log) as f:
            return [l.strip() for l in f if not l.startswith("-p get")]

    def run_pi5(self, argv):
        board = FakeBoard()
        board.start()
        try:
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(rpc, "is_pi5", return_value=True), \
                 contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = rpc.main(["--keep-daemon", "--attempts", "3", "--device", board.path] + argv)
            return rc, out.getvalue(), err.getvalue(), board
        finally:
            board.stop()

    def test_wake_sequence_and_uart_mode(self):
        self._fake_pinctrl()
        rc, out, err, board = self.run_pi5(["-b", "7"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(board.eeprom[0x15], 7)
        self.assertEqual(self._calls(), [
            "-p set GPIO15 op",
            "-p set GPIO15 dh", "-p set GPIO15 dl", "-p set GPIO15 dh",
            "-p set GPIO15 dl", "-p set GPIO15 dh", "-p set GPIO15 dl",
            "-p set GPIO14 a4", "-p set GPIO15 a4",       # UART RP1 = a4 (not a0)
            "-p set GPIO14 ip pd",                         # fin : comme irswitch.sh
        ])

    def test_old_pinctrl_without_dash_p(self):
        self._fake_pinctrl(reject_p=True)
        rc, _, err, _ = self.run_pi5(["-l"])
        self.assertEqual(rc, 0, err)
        calls = self._calls()
        self.assertIn("set 14 a4", calls)
        self.assertEqual(calls[-1], "set 14 ip pd")

    def test_pi5_never_uses_gpiomem(self):
        with mock.patch.object(rpc, "is_pi5", return_value=True), \
             mock.patch.object(rpc.shutil, "which", return_value=None), \
             mock.patch.object(rpc.os.path, "exists", return_value=False):
            with self.assertRaises(rpc.BoardError):
                rpc.make_gpio("auto")

    def test_default_device_prefers_ttyAMA0_on_pi5(self):
        with mock.patch.object(rpc, "is_pi5", return_value=True), \
             mock.patch.object(rpc.os.path, "exists", return_value=True):
            self.assertEqual(rpc.default_device(), "/dev/ttyAMA0")
        with mock.patch.object(rpc, "is_pi5", return_value=False), \
             mock.patch.object(rpc.os.path, "exists", return_value=True):
            self.assertEqual(rpc.default_device(), "/dev/serial0")


    def test_check_shows_connection_pi5(self):
        self._fake_pinctrl()
        rc, out, err, _ = self.run_pi5(["--check"])
        self.assertEqual(rc, 0, err)
        self.assertIn("Connection used by this tool:", out)
        self.assertIn("GPIO14 = TXD (header pin 8", out)
        self.assertIn("GPIO15 = RXD (pin 10", out)
        self.assertIn("pinctrl (", out)
        self.assertIn("UART function = a4", out)


class ConnectionBlock(unittest.TestCase):
    def setUp(self):
        self.b = FakeBoard()
        self.b.start()

    def tearDown(self):
        self.b.stop()

    def test_no_gpio_no_daemon(self):
        with mock.patch.object(rpc, "_daemon_pids", return_value=[]):
            rc, out, _ = run_tool(self.b, "--check")
        self.assertEqual(rc, 0)
        self.assertIn("GPIO access: none (--gpio none", out)
        self.assertIn("Serial port: %s" % self.b.path, out)
        self.assertNotIn("auto-detected", out)       # --device given
        self.assertIn("--keep-daemon: no irswitch.sh running", out)      # run_tool adds --keep-daemon
        self.assertIn("pins not touched", out)

    def test_no_daemon_without_keep_daemon(self):
        with mock.patch.object(rpc, "_daemon_pids", return_value=[]):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = rpc.main(["--gpio", "none", "--attempts", "3", "--device", self.b.path, "--check"])
        self.assertEqual(rc, 0)
        self.assertIn("irswitch.sh: no irswitch.sh running: nothing to pause", out.getvalue())

    def test_daemon_paused_and_resumed(self):
        with mock.patch.object(rpc, "_daemon_pids", return_value=[4242]), \
             mock.patch.object(rpc, "_signal_all") as sig:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = rpc.main(["--gpio", "none", "--attempts", "3", "--device", self.b.path, "--check"])
        self.assertEqual(rc, 0)
        self.assertIn("irswitch.sh (process 4242) paused during configuration, resumed at the end",
                      out.getvalue())
        self.assertEqual([c.args for c in sig.call_args_list],
                         [([4242], rpc.signal.SIGSTOP), ([4242], rpc.signal.SIGCONT)])

    def test_keep_daemon_state(self):
        with mock.patch.object(rpc, "_daemon_pids", return_value=[4242]):
            rc, out, _ = run_tool(self.b, "--check")        # run_tool adds --keep-daemon
        self.assertEqual(rc, 0)
        self.assertIn("--keep-daemon: irswitch.sh left running (process 4242)", out)

    def test_no_connection_block_without_check(self):
        for argv in (("-b=5",), ("-l",)):
            rc, out, _ = run_tool(self.b, *argv)
            self.assertNotIn("Connection used", out)
            self.assertNotIn("Diagnostics:", out)
            self.assertNotIn("Configuration check", out)

    def test_list_output_is_the_classic_one(self):
        rc, out, _ = run_tool(self.b, "-l")
        self.assertEqual(rc, 0)
        self.assertTrue(out.rstrip().endswith("Successfully completed."))
        body = out[out.index("Current RemotePi Board configuration"):]
        self.assertNotIn("Raspberry Pi:", body)
        self.assertTrue(body.endswith("Auto power-on timer : DISABLED\n\nSuccessfully completed.\n"))


class Check(unittest.TestCase):
    def levels(self, results):
        return [r[0] for r in results]

    def test_uptime(self):
        self.assertEqual(self.levels(rpc.check_uptime(30, 75)), ["WARNING"])
        self.assertEqual(self.levels(rpc.check_uptime(89, 75)), ["WARNING"])
        self.assertEqual(self.levels(rpc.check_uptime(91, 75)), ["OK"])
        self.assertEqual(self.levels(rpc.check_uptime(None, 75)), ["INFO"])

    def test_port(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(self.levels(rpc.check_port(d + "/absent", d + "/absent", False)), ["ERROR"])
        f = os.path.join(d, "tty")
        open(f, "w").close()
        self.assertEqual(self.levels(rpc.check_port(f, f, False)), ["OK"])
        r = rpc.check_port(f, "/dev/ttyAMA10", True)
        self.assertEqual(self.levels(r), ["ERROR"])
        self.assertIn("ttyAMA10", r[0][2])

    def test_console(self):
        with mock.patch.object(rpc.os.path, "realpath", side_effect=lambda p: "/dev/ttyAMA0" if p == "/dev/serial0" else p):
            self.assertEqual(self.levels(rpc.check_console("console=serial0,115200", "/dev/ttyAMA0")), ["ERROR"])
        self.assertEqual(self.levels(rpc.check_console("console=tty1", "/dev/ttyAMA0")), ["OK"])
        self.assertEqual(self.levels(rpc.check_console("console=ttyS0,115200", "/dev/ttyAMA0")), ["OK"])

    def test_port_holders_finds_open_descriptor(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "tty")
        fd = os.open(f, os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, fd)
        found = rpc.port_holders(os.path.realpath(f), skip=-1)
        self.assertIn(os.getpid(), [p for p, _ in found])
        self.assertEqual(rpc.port_holders(os.path.realpath(f)), [])       # the process itself is excluded
        self.assertEqual(self.levels(rpc.check_holders(found)), ["WARNING"])
        self.assertEqual(self.levels(rpc.check_holders([])), ["OK"])

    def test_uart_type_and_stale_config(self):
        r = rpc.check_uart_type("/dev/ttyS0", False, "/boot/config.txt", [], 0, 1000, 2000)
        self.assertIn("WARNING", self.levels(r))
        # boot = 2000 - 1000 = 1000: config modified at 1500 => after boot
        r = rpc.check_uart_type("/dev/ttyAMA0", False, "/boot/config.txt", ["enable_uart=1"], 1500, 1000, 2000)
        self.assertEqual(self.levels(r), ["OK", "WARNING"])
        r = rpc.check_uart_type("/dev/ttyAMA0", False, "/boot/config.txt", ["enable_uart=1"], 100, 1000, 2000)
        self.assertEqual(self.levels(r), ["OK", "OK"])
        r = rpc.check_uart_type("/dev/ttyAMA0", True, None, [], None, 1000, 2000)
        self.assertEqual(self.levels(r), ["INFO"])

    def test_scripts(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        def mk(name, text, mode):
            p = os.path.join(d, name)
            with open(p, "w") as f:
                f.write(text)
            os.chmod(p, mode)
        mk("irswitch.sh", "#!/bin/sh\n", 0o755)
        mk("shutdown.sh", "#!/bin/sh\n", 0o644)                       # not executable
        mk("autostart.sh", "echo nothing\n", 0o755)                      # does not start irswitch
        r = rpc.check_scripts([100], {100: "S"}, [d])
        self.assertEqual([(x[0], x[1]) for x in r], [("OK", "irswitch.sh"), ("OK", "irswitch.sh"),
                         ("WARNING", "shutdown.sh"), ("WARNING", "autostart.sh")])
        mk("autostart.sh", "/storage/.config/irswitch.sh &\n", 0o755)
        mk("shutdown.sh", "x", 0o755)
        self.assertTrue(all(x[0] == "OK" for x in rpc.check_scripts([100], {100: "S"}, [d])))
        self.assertEqual(rpc.check_scripts([], {}, [d])[0][0], "WARNING")
        self.assertIn("2 instances", rpc.check_scripts([1, 2], {}, [d])[0][2])
        self.assertIn("SIGSTOP", rpc.check_scripts([100], {100: "T"}, [d])[0][2])
        self.assertEqual(rpc.check_scripts([100], {100: "S"}, [d + "/nope"])[1][0], "INFO")

    def test_gpio14(self):
        self.assertEqual(rpc.check_gpio14(None, True), [])
        self.assertEqual(rpc.check_gpio14(1, True)[0][0], "WARNING")
        self.assertEqual(rpc.check_gpio14(1, False)[0][0], "OK")
        self.assertEqual(rpc.check_gpio14(0, True)[0][0], "OK")

    def _raw(self, **kw):
        raw = {a: 0xFF for a in range(0x1A)}
        for k, v in kw.items():
            raw[int(k[1:])] = v
        return raw

    def test_eeprom_checks(self):
        r = rpc.check_eeprom(self._raw())
        self.assertEqual([x[0] for x in r], ["INFO", "INFO", "OK"])
        raw = self._raw()
        raw.update({1: 2, 2: 0, 3: 7, 4: 0, 5: 12, 6: 2, 7: 0, 8: 7, 9: 0, 10: 12})
        r = rpc.check_eeprom(raw)
        self.assertTrue(any("toggle" in x[2] for x in r))
        raw.update({6: 99, 0x15: 60, 0x19: 150, 0x14: 7})
        r = rpc.check_eeprom(raw)
        labels = [x[1] for x in r if x[0] == "WARNING"]
        self.assertEqual(sorted(labels), ["Button LED", "Green LED", "Key OFF", "Power-on state"])
        raw[0x19] = 41
        self.assertTrue(any(x[0] == "INFO" and x[1] == "Green LED" for x in rpc.check_eeprom(raw)))

    def test_link_and_power(self):
        class B:
            def __init__(self, fn): self.echo = fn
        self.assertEqual(rpc.check_link(B(lambda v: v))[0][0], "OK")
        self.assertEqual(rpc.check_link(B(lambda v: v ^ 1))[0][0], "ERROR")
        def boom(v): raise rpc.BoardError("timeout")
        self.assertEqual(rpc.check_link(B(boom))[0][0], "ERROR")
        sent = []
        rpc.check_link(B(lambda v: sent.append(v) or v))
        self.assertNotIn(0xFF, sent)                                  # 0xFF = exit command
        fake = mock.Mock(stdout=b"throttled=0x50005\n")
        with mock.patch.object(rpc.subprocess, "run", return_value=fake):
            r = rpc.check_power()
        self.assertEqual(r[0][0], "WARNING")
        self.assertIn("under-voltage", r[0][2])
        fake = mock.Mock(stdout=b"throttled=0x0\n")
        with mock.patch.object(rpc.subprocess, "run", return_value=fake):
            self.assertEqual(rpc.check_power()[0][0], "OK")
        with mock.patch.object(rpc.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(rpc.check_power(), [])

    def test_pinctrl_level_parsing(self):
        g = rpc.GpioPinctrl.__new__(rpc.GpioPinctrl)
        for out, lvl in (("14: ip pd | lo // GPIO14 = input", 0), ("14: a4 pn | hi // GPIO14 = TXD0", 1), ("", None)):
            g.state = lambda pin, o=out: o
            self.assertEqual(g.level(14), lvl)


class Prerequisites(unittest.TestCase):
    def test_all_modules_present_here(self):
        self.assertEqual(rpc._missing_modules(), [])
        self.assertEqual(rpc.check_modules()[0][0], "OK")

    def test_missing_module_detected(self):
        miss = rpc._missing_modules(("os", "module_that_does_not_exist"))
        self.assertEqual([m[0] for m in miss], ["module_that_does_not_exist"])
        with mock.patch.object(rpc, "_missing_modules", return_value=[("termios", "x")]):
            r = rpc.check_modules()
        self.assertEqual(r[0][0], "ERROR")
        self.assertIn("termios", r[0][2])

    def test_start_is_refused_with_clear_message_when_module_missing(self):
        import subprocess, sys as _sys
        code = ("import sys, runpy; sys.modules['termios'] = None; "
                "runpy.run_path(%r, run_name='x')" % os.path.join(HERE, "remotepi-config"))
        r = subprocess.run([_sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot start", r.stderr)
        self.assertIn("termios", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_programs(self):
        with mock.patch.object(rpc.shutil, "which", return_value=None), \
             mock.patch.object(rpc.os.path, "exists", return_value=False):
            r = {x[1]: x[0] for x in rpc.check_programs(True)}
            self.assertEqual(r["pinctrl"], "ERROR")
            self.assertEqual(r["poweroff"], "WARNING")
            self.assertEqual(r["vcgencmd"], "INFO")
            self.assertEqual({x[1]: x[0] for x in rpc.check_programs(False)}["pinctrl"], "INFO")
        with mock.patch.object(rpc.shutil, "which", side_effect=lambda n: "/usr/bin/" + n):
            r = {x[1]: x[0] for x in rpc.check_programs(True)}
            self.assertEqual((r["pinctrl"], r["poweroff"], r["vcgencmd"]), ("OK", "OK", "OK"))

    def test_sleep_without_fractions_is_flagged(self):
        real_run = rpc.subprocess.run
        def run(cmd, *a, **k):
            if cmd[0] == "sleep":
                return mock.Mock(returncode=1)
            return real_run(cmd, *a, **k)
        with mock.patch.object(rpc.subprocess, "run", side_effect=run):
            r = {x[1]: x[0] for x in rpc.check_programs(False)}
        self.assertEqual(r["sleep"], "WARNING")


class CheckRun(unittest.TestCase):
    def test_check_readonly_and_exit_zero(self):
        b = FakeBoard()
        b.start()
        try:
            rc, out, err = run_tool(b, "--check")
        finally:
            b.stop()
        self.assertEqual(rc, 0, err)
        self.assertIn("Configuration check:", out)
        self.assertIn("Summary:", out)
        self.assertNotIn(0x0B, b.log)                  # no write
        self.assertNotIn(0x14, b.log)                  # no reset either
        self.assertFalse(b.in_config)

    def test_check_error_gives_exit_code_1(self):
        b = FakeBoard()
        b.start()
        try:
            with mock.patch.object(rpc, "check_link", return_value=[("ERROR", "Link", "simulated", "advice")]):
                rc, out, err = run_tool(b, "--check")
        finally:
            b.stop()
        self.assertEqual(rc, 1)
        self.assertIn("[ERROR    ] Link", out)
        self.assertIn("-> advice", out)
        self.assertIn("errors were detected", err)

    def test_check_when_board_silent_still_reports(self):
        b = FakeBoard(respond=False)
        b.start()
        try:
            rc, out, err = run_tool(b, "--check")
        finally:
            b.stop()
        self.assertEqual(rc, 1)
        self.assertIn("Configuration check:", out)
        self.assertIn("[ERROR    ] Link", out)
        self.assertIn("No response from RemotePi Board", err)

    def test_check_alone_is_an_action(self):
        b = FakeBoard()
        b.start()
        try:
            rc, out, _ = run_tool(b, "--check")
        finally:
            b.stop()
        self.assertNotIn("Usage:", out)

    def test_check_lists_errors_first(self):
        b = FakeBoard()
        b.start()
        try:
            with mock.patch.object(rpc, "check_link", return_value=[("ERROR", "Link", "x", "y")]):
                _, out, _ = run_tool(b, "--check")
        finally:
            b.stop()
        lines = [l for l in out.splitlines() if l.startswith("[")]
        self.assertTrue(lines[0].startswith("[ERROR"))
        self.assertTrue(lines[-1].startswith("[OK"))


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.b = FakeBoard()
        self.b.start()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def tearDown(self):
        self.b.stop()

    def _write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_uart_config_keeps_only_active_uart_lines(self):
        path = self._write("config.txt", "# comment\nenable_uart=1\n#dtoverlay=disable-bt\n"
                           "dtparam=uart0\ndtoverlay=vc4-kms-v3d\n dtoverlay=disable-bt\narm_64bit=1\n")
        f, lines = rpc.uart_config([self.dir + "/absent", path])
        self.assertEqual(f, path)
        self.assertEqual(lines, ["enable_uart=1", "dtparam=uart0", "dtoverlay=disable-bt"])
        self.assertEqual(rpc.uart_config([self.dir + "/absent"]), (None, []))

    def test_serial_console_detection(self):
        self.assertEqual(rpc.serial_console("root=/dev/mmcblk0p2 console=serial0,115200 console=tty1"),
                         ["console=serial0,115200"])
        self.assertEqual(rpc.serial_console("console=tty1 quiet"), [])
        self.assertEqual(rpc.serial_console(None), [])

    def test_os_pretty_name(self):
        path = self._write("os-release", 'NAME="LibreELEC"\nPRETTY_NAME="LibreELEC (community): nightly-20261124"\n')
        self.assertEqual(rpc.os_pretty_name(path), "LibreELEC (community): nightly-20261124")
        self.assertIsNone(rpc.os_pretty_name(self.dir + "/absent"))

    def test_serial_report_follows_symlink(self):
        link = os.path.join(self.dir, "serial0")
        os.symlink(self.b.path, link)
        real, text = rpc.serial_report(link)
        self.assertEqual(real, os.path.realpath(self.b.path))
        self.assertIn("-> " + real, text)
        self.assertIn("read yes, write yes", text)
        self.assertIn("MISSING", rpc.serial_report(self.dir + "/absent")[1])

    def test_check_prints_diagnostics(self):
        rc, out, _ = run_tool(self.b, "--check")
        self.assertEqual(rc, 0)
        for needle in ("Diagnostics:", "Tool            : remotepi-config %s" % rpc.__version__,
                       "System", "User", "Serial port", "Ports present", "Serial console",
                       "config.txt", "GPIO14 (TXD)    : not read (--gpio none)", "GPIO15 (RXD)",
                       "Link            : connected after 1 attempt(s)",
                       "Bootloader      : version 1", "Echo test       : OK (0x5A echoed back)"):
            self.assertIn(needle, out)

    def test_diagnostics_never_break_check(self):
        with mock.patch.object(rpc.Board, "bootloader", side_effect=rpc.BoardError("boom")), \
             mock.patch.object(rpc.Board, "echo", return_value=0x11):
            rc, out, _ = run_tool(self.b, "--check")
        self.assertEqual(rc, 1)                       # the wrong simulated echo is a check ERROR
        self.assertIn("Bootloader      : unavailable (boom)", out)
        self.assertIn("UNEXPECTED RESPONSE (0x11 instead of 0x5A)", out)
        self.assertIn("Summary:", out)

    def test_console_warning_only_on_used_port(self):
        real_read = rpc._read_text
        def read(p):
            return "console=ttyS0,115200" if p == "/proc/cmdline" else real_read(p)
        with mock.patch.object(rpc, "_read_text", side_effect=read):
            _, out, _ = run_tool(self.b, "--check")
            self.assertIn("console=ttyS0,115200: not the board's port", out)
            # /dev/ttyS0 now points to the port used by the tool
            with mock.patch.object(rpc.os.path, "realpath",
                                   side_effect=lambda p: self.b.path if p == "/dev/ttyS0" else p):
                _, out, _ = run_tool(self.b, "--check")
        self.assertIn("ACTIVE on the port in use (console=ttyS0,115200)", out)

    def test_no_diagnostics_without_check(self):
        rc, out, _ = run_tool(self.b, "-b=5")
        self.assertNotIn("Diagnostics:", out)

    def test_gpiomem_state_names(self):
        g = rpc.GpioMem.__new__(rpc.GpioMem)
        g.regs = [0] * 8
        g.regs[1] = (4 << 12) | (3 << 15)           # GPIO14 = ALT0, GPIO15 = ALT4
        self.assertEqual(g.state(14), "ALT0")
        self.assertEqual(g.state(15), "ALT4")
        self.assertEqual(g.state(10), "IN")


class BackupRestore(unittest.TestCase):
    def setUp(self):
        self.b = FakeBoard()
        self.b.eeprom.update({1: 2, 2: 0, 3: 7, 4: 0, 5: 12, 6: 7, 7: 1, 8: 2, 9: 3, 10: 4,
                              0x14: 0, 0x15: 9, 0x19: 40, 0xFF: 0x5A})
        self.b.start()
        self.dir = tempfile.mkdtemp()
        self.f = os.path.join(self.dir, "backup.json")

    def tearDown(self):
        self.b.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_backup_roundtrip_after_reset(self):
        before = dict(self.b.eeprom)
        rc, out, _ = run_tool(self.b, "--backup", self.f, "-r=RESET")
        self.assertEqual(rc, 0)
        self.assertIn("EEPROM saved", out)
        self.assertEqual(self.b.eeprom[1], 0xFF)           # reset applied AFTER the backup
        rc, out, _ = run_tool(self.b, "--restore", self.f, "-l")
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom, before)
        self.assertIn("byte(s) changed and verified", out)
        self.assertIn("Protocol : NEC", out)

    def test_restore_writes_only_differences(self):
        run_tool(self.b, "--backup", self.f)
        self.b.eeprom[0x15] = 33
        self.b.log.clear()
        rc, out, _ = run_tool(self.b, "--restore", self.f)
        self.assertEqual(rc, 0)
        self.assertEqual(self.b.eeprom[0x15], 9)
        self.assertEqual(self.b.log.count(0x0B), 1)         # a single write
        self.assertIn("1 byte(s) changed", out)

    def test_backup_never_overwrites(self):
        open(self.f, "w").write("precious")
        rc, _, err = run_tool(self.b, "--backup", self.f, "-b=5")
        self.assertEqual(rc, 1)
        self.assertIn("already exists", err)
        self.assertEqual(open(self.f).read(), "precious")
        self.assertEqual(self.b.eeprom[0x15], 9)            # nothing was changed on the board

    def test_restore_rejects_corrupt_file(self):
        run_tool(self.b, "--backup", self.f)
        import json
        obj = json.load(open(self.f))
        obj["eeprom"] = ("00" if obj["eeprom"][:2] != "00" else "01") + obj["eeprom"][2:]   # one altered byte
        json.dump(obj, open(self.f, "w"))
        rc, _, err = run_tool(self.b, "--restore", self.f)
        self.assertEqual(rc, 1)
        self.assertIn("Corrupted", err)

    def test_restore_rejects_garbage_and_missing(self):
        open(self.f, "w").write("not json")
        self.assertEqual(run_tool(self.b, "--restore", self.f)[0], 1)
        self.assertEqual(run_tool(self.b, "--restore", self.f + ".absent")[0], 1)

    def test_restore_firmware_mismatch(self):
        run_tool(self.b, "--backup", self.f)
        self.b.firmware = 3
        rc, _, err = run_tool(self.b, "--restore", self.f)
        self.assertEqual(rc, 1)
        self.assertIn("This tool only supports firmware V2.0", err)

    def test_restore_not_combinable(self):
        run_tool(self.b, "--backup", self.f)
        for extra in (["-b=5"], ["-r=RESET"], ["-c", "on"], ["--backup", self.f + "2"]):
            rc, _, _ = run_tool(self.b, "--restore", self.f, *extra)
            self.assertEqual(rc, 2, extra)
        self.assertEqual(self.b.eeprom[0x15], 9)


class Tables(unittest.TestCase):
    def test_protocol_indices_match_original(self):
        # indices read from the original binary (positions in the 20-byte table)
        for idx, name in {0: "NOT DEFINED", 1: "SIRCS", 2: "NEC", 7: "RC5", 9: "RC6",
                          18: "FDC", 20: "JVC", 38: "RCMM12"}.items():
            self.assertEqual(rpc.PROTOCOLS[idx], name)
        self.assertEqual(len(rpc.PROTOCOLS), 41)


if __name__ == "__main__":
    unittest.main(verbosity=2)
