"""Çoklu monitör tam siyah ekran karartma ve kilitleme yöneticisi."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import tkinter as tk
from typing import Optional

from .win32_api import AudioController, force_topmost, get_monitors


user32 = ctypes.windll.user32
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
GA_ROOT = 2


def _get_root_hwnd(widget: tk.Misc) -> int:
    """Tkinter penceresinin gerçek üst düzey Win32 HWND tanıtıcısını döndürür."""
    wid = widget.winfo_id()
    if not wid:
        return 0
    return int(user32.GetAncestor(wintypes.HWND(wid), GA_ROOT) or wid)


def _place_window_exact(hwnd: int, x: int, y: int, width: int, height: int) -> None:
    """Pencereyi fiziksel piksel koordinatlarına ve en üst katmana yerleştirir."""
    if not hwnd:
        return
    user32.SetWindowPos(
        wintypes.HWND(hwnd),
        HWND_TOPMOST,
        int(x),
        int(y),
        int(width),
        int(height),
        SWP_NOACTIVATE | SWP_SHOWWINDOW,
    )


class ScreenBlackoutManager:
    """Tüm bağlı monitörleri karartan ve yalnızca aynı kısayol ile açan yönetici."""

    def __init__(self, root: tk.Misc, audio: Optional[AudioController] = None) -> None:
        self._root = root
        self._audio = audio or AudioController()
        self._windows: list[tk.Toplevel] = []
        self._window_bounds: list[tuple[int, int, int, int]] = []
        self._is_active = False
        self._strict_lock = True
        self._topmost_job: Optional[str] = None
        self._hint_job: Optional[str] = None
        self._muted_by_blackout = False
        self._prior_mute: Optional[bool] = None

    @property
    def is_active(self) -> bool:
        return self._is_active

    def activate(
        self,
        opacity: float = 1.0,
        hide_cursor: bool = True,
        mute_audio: bool = False,
        strict_lock: bool = True,
        show_hint: bool = True,
        hotkey_label: str = "F9",
    ) -> None:
        """Tüm monitörleri siyah katmanla kaplar."""
        if self._is_active:
            return

        self._strict_lock = strict_lock
        self._windows.clear()
        self._window_bounds.clear()
        safe_alpha = max(0.4, min(1.0, float(opacity)))
        cursor_style = "none" if hide_cursor else ""

        monitors = get_monitors()
        for idx, mon in enumerate(monitors):
            win = tk.Toplevel(self._root)
            win.overrideredirect(True)
            win.maxsize(100000, 100000)
            win.configure(bg="#000000", cursor=cursor_style)
            win.attributes("-topmost", True)
            win.attributes("-alpha", safe_alpha)
            # Tk'de negatif koordinatların alttan ofset sayılmaması için "+{x}+{y}" biçimi kullanılır
            win.geometry(f"{mon.width}x{mon.height}+{mon.x}+{mon.y}")
            win.protocol("WM_DELETE_WINDOW", lambda: None)

            # Fare tıklamaları ve klavye olayları karartmayı kapatamaz
            win.bind("<Escape>", lambda _e: "break")
            win.bind("<Alt-F4>", lambda _e: "break")
            win.bind("<Button-1>", lambda _e: "break")
            win.bind("<Button-3>", lambda _e: "break")

            if idx == 0 and show_hint:
                hint = tk.Label(
                    win,
                    text=f"Ekranlar karartıldı  •  Açmak için tekrar basın: {hotkey_label}",
                    bg="#000000",
                    fg="#6B7280",
                    font=("Segoe UI", 12),
                )
                hint.place(relx=0.5, rely=0.94, anchor="center")
                self._hint_job = self._root.after(1800, lambda lbl=hint: self._destroy_hint(lbl))

            win.update_idletasks()
            top_hwnd = _get_root_hwnd(win)
            _place_window_exact(top_hwnd, mon.x, mon.y, mon.width, mon.height)
            win.update()
            _place_window_exact(top_hwnd, mon.x, mon.y, mon.width, mon.height)

            self._windows.append(win)
            self._window_bounds.append((mon.x, mon.y, mon.width, mon.height))

        if mute_audio:
            prior = self._audio.get_mute()
            if prior is False:
                if self._audio.set_mute(True):
                    self._prior_mute = False
                    self._muted_by_blackout = True
            else:
                self._prior_mute = prior
                self._muted_by_blackout = False

        self._is_active = True
        self._schedule_topmost_guard()

    def deactivate(self) -> None:
        """Karartma katmanlarını kaldırır ve önceki ses durumunu geri yükler."""
        if not self._is_active:
            return

        self._is_active = False

        if self._topmost_job is not None:
            try:
                self._root.after_cancel(self._topmost_job)
            except Exception:
                pass
            self._topmost_job = None

        if self._hint_job is not None:
            try:
                self._root.after_cancel(self._hint_job)
            except Exception:
                pass
            self._hint_job = None

        for win in self._windows:
            try:
                win.destroy()
            except Exception:
                pass
        self._windows.clear()
        self._window_bounds.clear()

        if self._muted_by_blackout and self._prior_mute is False:
            self._audio.set_mute(False)
        self._muted_by_blackout = False
        self._prior_mute = None

    def toggle(
        self,
        opacity: float = 1.0,
        hide_cursor: bool = True,
        mute_audio: bool = False,
        strict_lock: bool = True,
        show_hint: bool = True,
        hotkey_label: str = "F9",
    ) -> bool:
        """Karartma durumunu tersine çevirir; yeni aktiflik durumunu döner."""
        if self._is_active:
            self.deactivate()
            return False
        self.activate(
            opacity=opacity,
            hide_cursor=hide_cursor,
            mute_audio=mute_audio,
            strict_lock=strict_lock,
            show_hint=show_hint,
            hotkey_label=hotkey_label,
        )
        return True

    def _destroy_hint(self, label: tk.Label) -> None:
        self._hint_job = None
        try:
            if label.winfo_exists():
                label.destroy()
        except Exception:
            pass

    def _schedule_topmost_guard(self) -> None:
        if not self._is_active:
            return
        for win, bounds in zip(self._windows, self._window_bounds):
            try:
                if win.winfo_exists():
                    top_hwnd = _get_root_hwnd(win)
                    if self._strict_lock:
                        _place_window_exact(top_hwnd, *bounds)
                    else:
                        force_topmost(top_hwnd)
            except Exception:
                pass
        self._topmost_job = self._root.after(350, self._schedule_topmost_guard)
