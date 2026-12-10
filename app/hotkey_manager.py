"""Global Windows düşük seviyeli klavye kancası (WH_KEYBOARD_LL) ve kısayol yönetimi."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_int, c_void_p, windll
from ctypes import wintypes
import threading
from typing import Callable, Optional

from .config import HotkeyConfig


user32 = windll.user32
kernel32 = windll.kernel32

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C

MODIFIER_VKS = {
    VK_SHIFT,
    VK_CONTROL,
    VK_MENU,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_LMENU,
    VK_RMENU,
    VK_LWIN,
    VK_RWIN,
}

SPECIAL_VK_NAMES: dict[int, str] = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x13: "Pause",
    0x14: "CapsLock",
    0x1B: "Esc",
    0x20: "Space",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "End",
    0x24: "Home",
    0x25: "Sol Ok",
    0x26: "Yukarı Ok",
    0x27: "Sağ Ok",
    0x28: "Aşağı Ok",
    0x2C: "PrintScreen",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5D: "Menu",
    0x6A: "Num*",
    0x6B: "Num+",
    0x6D: "Num-",
    0x6E: "Num.",
    0x6F: "Num/",
    0x90: "NumLock",
    0x91: "ScrollLock",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "`",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
}

for _i in range(1, 25):
    SPECIAL_VK_NAMES[0x6F + _i] = f"F{_i}"
for _i in range(10):
    SPECIAL_VK_NAMES[0x60 + _i] = f"Num{_i}"
for _i in range(10):
    SPECIAL_VK_NAMES[0x30 + _i] = str(_i)
for _i in range(26):
    SPECIAL_VK_NAMES[0x41 + _i] = chr(0x41 + _i)


LRESULT = wintypes.LPARAM
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = c_void_p
user32.CallNextHookEx.argtypes = [c_void_p, c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [c_int]
user32.GetAsyncKeyState.restype = wintypes.SHORT
user32.GetMessageW.argtypes = [POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL


class KBDLLHOOKSTRUCT(Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


def vk_to_label(vk: int) -> str:
    """Win32 sanal tuş kodunu okunabilir tuş adına çevirir."""
    if vk in SPECIAL_VK_NAMES:
        return SPECIAL_VK_NAMES[vk]
    return f"VK_{vk:02X}"


def format_hotkey(vk: int, ctrl: bool = False, alt: bool = False, shift: bool = False) -> str:
    """Kısayol tuşunu insan tarafından okunabilir metne çevirir."""
    parts: list[str] = []
    if ctrl:
        parts.append("Ctrl")
    if alt:
        parts.append("Alt")
    if shift:
        parts.append("Shift")
    parts.append(vk_to_label(vk))
    return "+".join(parts)


def matches_hotkey(spec: HotkeyConfig, vk: int, ctrl: bool, alt: bool, shift: bool) -> bool:
    """Basılan tuşun verilen kısayol tanımıyla eşleşip eşleşmediğini kontrol eder."""
    return (
        int(vk) == int(spec.vk)
        and bool(ctrl) == bool(spec.ctrl)
        and bool(alt) == bool(spec.alt)
        and bool(shift) == bool(spec.shift)
    )


def should_suppress_in_strict_lock(vk: int, ctrl: bool, alt: bool, _shift: bool) -> bool:
    """Katı karartma kilidi açıkken başka pencereye geçiren sistem tuşlarını engeller."""
    if vk in (VK_LWIN, VK_RWIN):
        return True
    if alt and vk in (0x09, 0x1B, 0x73):  # Alt+Tab, Alt+Esc, Alt+F4
        return True
    if ctrl and vk == 0x1B:  # Ctrl+Esc (Başlat menüsü)
        return True
    return False


def _is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


class GlobalHotkeyListener:
    """Arka plan thread'inde çalışan global klavye kancası yöneticisi."""

    def __init__(self, on_trigger: Callable[[str], None]) -> None:
        self._on_trigger = on_trigger
        self._lock = threading.Lock()
        self._hotkeys: dict[str, HotkeyConfig] = {}
        self._strict_lock = False
        self._capture_callback: Optional[Callable[[HotkeyConfig], None]] = None

        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hook_handle: Optional[int] = None
        self._hook_proc: Optional[HOOKPROC] = None
        self._pressed_vks: set[int] = set()
        self._ready_event = threading.Event()
        self._running = False

    def set_hotkey(self, slot: str, spec: Optional[HotkeyConfig]) -> None:
        with self._lock:
            if spec is None:
                self._hotkeys.pop(slot, None)
            else:
                self._hotkeys[slot] = spec

    def set_strict_lock(self, enabled: bool) -> None:
        with self._lock:
            self._strict_lock = bool(enabled)

    def start_capture(self, callback: Callable[[HotkeyConfig], None]) -> None:
        """Bir sonraki tuş basımını yeni kısayol olarak yakalar."""
        with self._lock:
            self._capture_callback = callback

    def cancel_capture(self) -> None:
        with self._lock:
            self._capture_callback = None

    def start(self) -> bool:
        """Klavye kancası thread'ini başlatır."""
        if self._running:
            return True
        self._ready_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="GlobalHotkeyHook", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=2.0)
        return self._hook_handle is not None

    def stop(self) -> None:
        """Klavye kancasını ve mesaj döngüsünü temiz şekilde durdurur."""
        self._running = False
        if self._thread_id is not None:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = None

    def _run_loop(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()

        def _low_level_handler(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0:
                kb = ctypes.cast(l_param, POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kb.vkCode)
                is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

                if is_up:
                    self._pressed_vks.discard(vk)
                elif is_down:
                    is_repeat = vk in self._pressed_vks
                    self._pressed_vks.add(vk)

                    ctrl = _is_key_down(VK_CONTROL) or _is_key_down(VK_LCONTROL) or _is_key_down(VK_RCONTROL)
                    alt = _is_key_down(VK_MENU) or _is_key_down(VK_LMENU) or _is_key_down(VK_RMENU)
                    shift = _is_key_down(VK_SHIFT) or _is_key_down(VK_LSHIFT) or _is_key_down(VK_RSHIFT)

                    with self._lock:
                        capture_cb = self._capture_callback
                        hotkeys_snapshot = dict(self._hotkeys)
                        strict_lock = self._strict_lock

                    if capture_cb is not None:
                        if vk not in MODIFIER_VKS and not is_repeat:
                            label = format_hotkey(vk, ctrl=ctrl, alt=alt, shift=shift)
                            new_spec = HotkeyConfig(vk=vk, ctrl=ctrl, alt=alt, shift=shift, label=label)
                            with self._lock:
                                self._capture_callback = None
                            try:
                                capture_cb(new_spec)
                            except Exception:
                                pass
                        return 1  # Yakalama modunda tuşu yut

                    matched_slot: Optional[str] = None
                    if not is_repeat:
                        for slot, spec in hotkeys_snapshot.items():
                            if matches_hotkey(spec, vk, ctrl, alt, shift):
                                matched_slot = slot
                                break

                    if matched_slot is not None:
                        try:
                            self._on_trigger(matched_slot)
                        except Exception:
                            pass
                        return 1  # Kısayolun alttaki uygulamaya geçmesini engelle

                    if strict_lock and should_suppress_in_strict_lock(vk, ctrl, alt, shift):
                        return 1

            return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc = HOOKPROC(_low_level_handler)
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        self._ready_event.set()

        if not self._hook_handle:
            self._running = False
            return

        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))

        if self._hook_handle:
            user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None
        self._hook_proc = None
