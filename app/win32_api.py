"""Windows Win32 API ve CoreAudio yardımcı fonksiyonları."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_float, c_int, c_uint, c_void_p, sizeof, windll
from ctypes import wintypes
from dataclasses import dataclass
import subprocess
import sys
import winreg
from typing import Optional


user32 = windll.user32
kernel32 = windll.kernel32
dwmapi = windll.dwmapi
ole32 = windll.ole32
powrprof = windll.powrprof

# DPI Awareness
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

# Execution state flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

# Window positioning & messages
HWND_TOPMOST = wintypes.HWND(-1)
HWND_BROADCAST = wintypes.HWND(0xFFFF)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170

# DWM Dark Mode
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19

# Registry Autostart
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "EkranKontrol"

CREATE_NO_WINDOW = 0x08000000


@dataclass(frozen=True)
class MonitorInfo:
    """Bağlı bir monitörün ekran koordinatları ve temel bilgileri."""

    device: str
    x: int
    y: int
    width: int
    height: int
    is_primary: bool


class RECT(Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFOEXW(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class LASTINPUTINFO(Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


class GUID(Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, uuid_str: str) -> "GUID":
        import uuid

        u = uuid.UUID(uuid_str)
        data4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
        return cls(u.time_low, u.time_mid, u.time_hi_version, data4)


def enable_dpi_awareness() -> None:
    """Çoklu monitör DPI ölçeklemesinin doğru çalışması için DPI farkındalığını açar."""
    try:
        user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        return
    except Exception:
        pass
    try:
        windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def get_monitors() -> list[MonitorInfo]:
    """Sistemdeki tüm bağlı monitörlerin piksel koordinatlarını döndürür."""
    monitors: list[MonitorInfo] = []

    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        POINTER(RECT),
        wintypes.LPARAM,
    )

    def _callback(hmonitor, _hdc, _lprect, _lparam) -> bool:
        info = MONITORINFOEXW()
        info.cbSize = sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, byref(info)):
            r = info.rcMonitor
            monitors.append(
                MonitorInfo(
                    device=info.szDevice.rstrip("\x00"),
                    x=int(r.left),
                    y=int(r.top),
                    width=int(r.right - r.left),
                    height=int(r.bottom - r.top),
                    is_primary=bool(info.dwFlags & 1),
                )
            )
        return True

    cb = MONITORENUMPROC(_callback)
    user32.EnumDisplayMonitors(None, None, cb, 0)

    if not monitors:
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        monitors.append(MonitorInfo(device="DISPLAY1", x=0, y=0, width=w, height=h, is_primary=True))

    monitors.sort(key=lambda m: (not m.is_primary, m.x, m.y))
    return monitors


def get_idle_seconds() -> float:
    """Son fare/klavye girdisinden bu yana geçen süreyi saniye olarak döndürür."""
    lii = LASTINPUTINFO()
    lii.cbSize = sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(byref(lii)):
        return 0.0
    kernel32.GetTickCount.restype = wintypes.DWORD
    now_ticks = kernel32.GetTickCount()
    elapsed_ms = (now_ticks - lii.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def get_uptime_seconds() -> float:
    """Bilgisayarın son açılıştan beri çalışma süresini saniye cinsinden döndürür."""
    kernel32.GetTickCount64.restype = ctypes.c_uint64
    return kernel32.GetTickCount64() / 1000.0


def set_keep_awake(enabled: bool) -> bool:
    """Windows'un uyku moduna veya ekran kapatmaya geçmesini engeller/serbest bırakır."""
    kernel32.SetThreadExecutionState.restype = wintypes.DWORD
    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if enabled else ES_CONTINUOUS
    res = kernel32.SetThreadExecutionState(flags)
    return res != 0


def set_dark_titlebar(hwnd: int) -> None:
    """Pencere başlık çubuğunu Windows 10/11 koyu temaya geçirir."""
    if not hwnd:
        return
    val = c_int(1)
    for attr in (DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_USE_IMMERSIVE_DARK_MODE_OLD):
        try:
            hr = dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, byref(val), sizeof(val))
            if hr == 0:
                return
        except Exception:
            continue


def force_topmost(hwnd: int) -> None:
    """Pencereyi tüm pencerelerin en üstünde (topmost) tutar."""
    if not hwnd:
        return
    user32.SetWindowPos(
        wintypes.HWND(hwnd),
        HWND_TOPMOST,
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
    )


def lock_workstation() -> None:
    """Windows oturumunu kilitler (Win+L ile aynı)."""
    user32.LockWorkStation()


def turn_off_monitors_dpms() -> None:
    """Monitörlere DPMS uyku (güç kapatma) sinyali gönderir."""
    user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)


def cancel_system_shutdown() -> None:
    """Bekleyen Windows sistem kapatmasını iptal eder (shutdown /a)."""
    subprocess.run(
        ["shutdown", "/a"],
        creationflags=CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def execute_power_action(action: str) -> None:
    """İstenen güç eylemini yürütür."""
    if action == "shutdown":
        subprocess.run(
            ["shutdown", "/s", "/f", "/t", "0"],
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    elif action == "restart":
        subprocess.run(
            ["shutdown", "/r", "/f", "/t", "0"],
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    elif action == "sleep":
        powrprof.SetSuspendState(False, True, False)
    elif action == "hibernate":
        powrprof.SetSuspendState(True, True, False)
    elif action == "lock":
        lock_workstation()
    elif action == "logoff":
        user32.ExitWindowsEx(0, 0)
    else:
        raise ValueError(f"Desteklenmeyen güç eylemi: {action}")


def is_autostart_enabled(value_name: str = AUTOSTART_VALUE_NAME) -> bool:
    """Windows başlangıcında otomatik çalışma kaydı var mı kontrol eder."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, value_name)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool, command: str, value_name: str = AUTOSTART_VALUE_NAME) -> None:
    """HKCU Run anahtarına Windows başlangıç kaydı ekler veya siler."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass


class AudioController:
    """Windows CoreAudio (IAudioEndpointVolume) üzerinden sessize alma/açma kontrolü."""

    CLSID_MMDeviceEnumerator = GUID.from_str("BCDE0395-E52F-467C-8E3D-C4579291692E")
    IID_IMMDeviceEnumerator = GUID.from_str("A95664D2-9614-4F35-A746-DE8DB63617E6")
    IID_IAudioEndpointVolume = GUID.from_str("5CDF2C82-841E-4546-9722-0CF74078229A")
    CLSCTX_ALL = 23
    E_RENDER = 0
    E_MULTIMEDIA = 1

    def _with_endpoint_volume(self, fn):
        ole32.CoInitialize(None)
        enumerator = c_void_p()
        device = c_void_p()
        endpoint = c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                byref(self.CLSID_MMDeviceEnumerator),
                None,
                self.CLSCTX_ALL,
                byref(self.IID_IMMDeviceEnumerator),
                byref(enumerator),
            )
            if hr != 0 or not enumerator:
                return None

            enum_vtable = ctypes.cast(enumerator, POINTER(POINTER(c_void_p))).contents
            get_default = ctypes.WINFUNCTYPE(
                ctypes.c_long, c_void_p, c_int, c_int, POINTER(c_void_p)
            )(enum_vtable[4])
            hr = get_default(enumerator, self.E_RENDER, self.E_MULTIMEDIA, byref(device))
            if hr != 0 or not device:
                return None

            dev_vtable = ctypes.cast(device, POINTER(POINTER(c_void_p))).contents
            activate = ctypes.WINFUNCTYPE(
                ctypes.c_long, c_void_p, POINTER(GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)
            )(dev_vtable[3])
            hr = activate(device, byref(self.IID_IAudioEndpointVolume), self.CLSCTX_ALL, None, byref(endpoint))
            if hr != 0 or not endpoint:
                return None

            return fn(endpoint)
        finally:
            for ptr in (endpoint, device, enumerator):
                if ptr and ptr.value:
                    vt = ctypes.cast(ptr, POINTER(POINTER(c_void_p))).contents
                    release = ctypes.WINFUNCTYPE(c_uint, c_void_p)(vt[2])
                    release(ptr)
            ole32.CoUninitialize()

    def get_mute(self) -> Optional[bool]:
        """Ana ses çıkışının sessizde olup olmadığını döndürür."""
        def _op(endpoint: c_void_p) -> Optional[bool]:
            vt = ctypes.cast(endpoint, POINTER(POINTER(c_void_p))).contents
            get_mute_fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, POINTER(wintypes.BOOL))(vt[15])
            muted = wintypes.BOOL()
            hr = get_mute_fn(endpoint, byref(muted))
            return bool(muted.value) if hr == 0 else None

        try:
            return self._with_endpoint_volume(_op)
        except Exception:
            return None

    def set_mute(self, muted: bool) -> bool:
        """Ana ses çıkışını sessize alır veya açar."""
        def _op(endpoint: c_void_p) -> bool:
            vt = ctypes.cast(endpoint, POINTER(POINTER(c_void_p))).contents
            set_mute_fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, wintypes.BOOL, c_void_p)(vt[14])
            hr = set_mute_fn(endpoint, wintypes.BOOL(1 if muted else 0), None)
            return hr == 0

        try:
            return bool(self._with_endpoint_volume(_op))
        except Exception:
            return False

    def toggle_mute(self) -> Optional[bool]:
        """Ses durumunu tersine çevirir ve yeni durumu döndürür."""
        current = self.get_mute()
        if current is None:
            return None
        new_state = not current
        if self.set_mute(new_state):
            return new_state
        return None

    def get_volume_scalar(self) -> Optional[float]:
        """Ana ses seviyesini 0.0 - 1.0 aralığında döndürür."""
        def _op(endpoint: c_void_p) -> Optional[float]:
            vt = ctypes.cast(endpoint, POINTER(POINTER(c_void_p))).contents
            get_vol_fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, POINTER(c_float))(vt[9])
            level = c_float()
            hr = get_vol_fn(endpoint, byref(level))
            return float(level.value) if hr == 0 else None

        try:
            return self._with_endpoint_volume(_op)
        except Exception:
            return None


def build_autostart_command() -> str:
    """Windows başlangıcı için çalışma dizininden bağımsız pythonw.exe komutunu oluşturur."""
    from pathlib import Path

    project_root = Path(__file__).resolve().parent.parent
    entry_script = project_root / "run.py"
    python_exe = Path(sys.executable)
    pythonw_exe = python_exe.with_name("pythonw.exe")
    exe = str(pythonw_exe if pythonw_exe.exists() else python_exe)
    return f'"{exe}" "{entry_script}" --minimized'
