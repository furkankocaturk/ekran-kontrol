"""EkranKontrol çekirdek modülleri için birim testleri."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from app.config import AppConfig, HotkeyConfig, load_config, save_config
from app.hotkey_manager import (
    VK_LWIN,
    format_hotkey,
    matches_hotkey,
    should_suppress_in_strict_lock,
    vk_to_label,
)
from app.power_scheduler import PowerScheduler, compute_next_clock_target, format_duration
from app.win32_api import AudioController, build_autostart_command, get_idle_seconds, get_monitors


class ConfigTests(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = AppConfig(
                blackout_hotkey=HotkeyConfig(vk=0x4B, ctrl=True, alt=True, shift=False, label="Ctrl+Alt+K"),
                blackout_opacity=0.85,
                scheduler_hour=3,
                scheduler_minute=45,
                mute_on_blackout=True,
            )
            save_config(cfg, path=path)
            loaded = load_config(path=path)
            self.assertEqual(loaded.blackout_hotkey.label, "Ctrl+Alt+K")
            self.assertEqual(loaded.blackout_hotkey.vk, 0x4B)
            self.assertTrue(loaded.blackout_hotkey.ctrl)
            self.assertAlmostEqual(loaded.blackout_opacity, 0.85)
            self.assertEqual(loaded.scheduler_hour, 3)
            self.assertEqual(loaded.scheduler_minute, 45)
            self.assertTrue(loaded.mute_on_blackout)

    def test_clamping_invalid_values(self) -> None:
        cfg = AppConfig.from_dict(
            {
                "blackout_opacity": 5.0,
                "scheduler_hour": 99,
                "scheduler_minute": -5,
                "scheduler_action": "invalid_action",
            }
        )
        self.assertEqual(cfg.blackout_opacity, 1.0)
        self.assertEqual(cfg.scheduler_hour, 23)
        self.assertEqual(cfg.scheduler_minute, 0)
        self.assertEqual(cfg.scheduler_action, "shutdown")


class HotkeyTests(unittest.TestCase):
    def test_format_and_match(self) -> None:
        self.assertEqual(vk_to_label(0x78), "F9")
        self.assertEqual(format_hotkey(0x42, ctrl=True, alt=True, shift=False), "Ctrl+Alt+B")
        spec = HotkeyConfig(vk=0x78, ctrl=False, alt=False, shift=False, label="F9")
        self.assertTrue(matches_hotkey(spec, 0x78, False, False, False))
        self.assertFalse(matches_hotkey(spec, 0x78, True, False, False))

    def test_strict_lock_suppression(self) -> None:
        self.assertTrue(should_suppress_in_strict_lock(VK_LWIN, False, False, False))
        self.assertTrue(should_suppress_in_strict_lock(0x09, False, True, False))  # Alt+Tab
        self.assertTrue(should_suppress_in_strict_lock(0x73, False, True, False))  # Alt+F4
        self.assertFalse(should_suppress_in_strict_lock(0x78, False, False, False))  # F9


class SchedulerTests(unittest.TestCase):
    def test_next_clock_target_rolls_to_tomorrow_if_passed(self) -> None:
        now = datetime(2026, 11, 29, 2, 30, 0)
        same_day = compute_next_clock_target(3, 0, now=now)
        next_day = compute_next_clock_target(2, 0, now=now)
        self.assertEqual(same_day, datetime(2026, 11, 29, 3, 0, 0))
        self.assertEqual(next_day, datetime(2026, 11, 30, 2, 0, 0))

    def test_countdown_warning_snooze_and_execute(self) -> None:
        sched = PowerScheduler()
        t0 = datetime(2026, 11, 29, 1, 0, 0)
        sched.schedule_countdown(total_seconds=120, action="shutdown", warn_before=True, now=t0)
        self.assertTrue(sched.is_active)
        self.assertEqual(sched.remaining_seconds(now=t0), 120)

        warnings: list[int] = []
        executed: list[str] = []

        # 65 sn kala henüz uyarı yok
        res = sched.tick(
            now=datetime(2026, 11, 29, 1, 0, 55),
            on_warning=lambda _t, rem: warnings.append(rem),
            on_execute=lambda t: executed.append(t.action),
        )
        self.assertIsNone(res)
        self.assertEqual(warnings, [])

        # 50 sn kala uyarı tetiklenir
        res = sched.tick(
            now=datetime(2026, 11, 29, 1, 1, 10),
            on_warning=lambda _t, rem: warnings.append(rem),
            on_execute=lambda t: executed.append(t.action),
        )
        self.assertEqual(res, "warning")
        self.assertEqual(len(warnings), 1)

        # +15 dk erteleme sonrası süre uzar
        sched.snooze(15, now=datetime(2026, 11, 29, 1, 1, 15))
        self.assertGreater(sched.remaining_seconds(now=datetime(2026, 11, 29, 1, 1, 15)), 900)

        # Hedef zamana ulaşınca çalışır ve görev temizlenir
        res = sched.tick(
            now=datetime(2026, 11, 29, 1, 18, 0),
            on_warning=lambda _t, rem: warnings.append(rem),
            on_execute=lambda t: executed.append(t.action),
        )
        self.assertEqual(res, "executed")
        self.assertEqual(executed, ["shutdown"])
        self.assertFalse(sched.is_active)

    def test_daily_repeat_reschedules(self) -> None:
        sched = PowerScheduler()
        t0 = datetime(2026, 11, 29, 1, 0, 0)
        sched.schedule_clock(hour=1, minute=5, action="blackout", warn_before=False, daily_repeat=True, now=t0)
        executed = []
        res = sched.tick(
            now=datetime(2026, 11, 29, 1, 5, 0),
            on_execute=lambda t: executed.append(t.action),
        )
        self.assertEqual(res, "executed")
        self.assertTrue(sched.is_active)
        self.assertEqual(sched.active_task.target_time, datetime(2026, 11, 30, 1, 5, 0))

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3661), "01:01:01")


class Win32SmokeTests(unittest.TestCase):
    def test_monitors_and_idle_and_audio(self) -> None:
        monitors = get_monitors()
        self.assertGreaterEqual(len(monitors), 1)
        self.assertGreaterEqual(get_idle_seconds(), 0.0)
        self.assertIn("run.py", build_autostart_command())
        ac = AudioController()
        _ = ac.get_mute()

    def test_blackout_windows_match_exact_monitor_bounds(self) -> None:
        import ctypes
        from ctypes import byref, wintypes
        import tkinter as tk
        from app.screen_blackout import ScreenBlackoutManager, _get_root_hwnd
        from app.win32_api import enable_dpi_awareness

        enable_dpi_awareness()
        monitors = get_monitors()
        root = tk.Tk()
        root.withdraw()
        try:
            mgr = ScreenBlackoutManager(root)
            mgr.activate(show_hint=False)
            self.assertEqual(len(mgr._windows), len(monitors))
            for win, mon in zip(mgr._windows, monitors):
                rect = wintypes.RECT()
                top_hwnd = _get_root_hwnd(win)
                ctypes.windll.user32.GetWindowRect(top_hwnd, byref(rect))
                self.assertEqual(
                    (rect.left, rect.top, rect.right, rect.bottom),
                    (mon.x, mon.y, mon.x + mon.width, mon.y + mon.height),
                )
            mgr.deactivate()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
