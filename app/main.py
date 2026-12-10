"""Uygulama giriş noktası ve tek örnek (single-instance) kilidi."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import sys

from .win32_api import enable_dpi_awareness


ERROR_ALREADY_EXISTS = 183


def _configure_mutex_api() -> ctypes.WinDLL:
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _acquire_single_instance_mutex(kernel32: ctypes.WinDLL) -> int | None:
    """Aynı anda iki örneğin çalışmasını önlemek için adlandırılmış mutex alır."""
    handle = kernel32.CreateMutexW(None, False, "Local\\EkranKontrol_SingleInstance_Mutex")
    if not handle:
        return None
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EkranKontrol PC Kontrol Merkezi")
    parser.add_argument("--minimized", action="store_true", help="Sistem tepsisine küçültülmüş başlat")
    args = parser.parse_args(argv)

    enable_dpi_awareness()

    kernel32 = _configure_mutex_api()
    mutex_handle = _acquire_single_instance_mutex(kernel32)
    if mutex_handle is None:
        ctypes.windll.user32.MessageBoxW(
            None,
            "EkranKontrol zaten çalışıyor. Sağ alttaki sistem tepsisinden pencereyi açabilirsiniz.",
            "EkranKontrol",
            0x40,  # MB_ICONINFORMATION
        )
        return 0

    try:
        from .ui import EkranKontrolApp

        app = EkranKontrolApp(start_minimized=args.minimized)
        app.mainloop()
    finally:
        kernel32.CloseHandle(mutex_handle)

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
