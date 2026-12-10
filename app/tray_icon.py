"""Sistem tepsisi (System Tray) ikonu ve menüsü."""

from __future__ import annotations

import threading
from typing import Callable, Optional

from PIL import Image, ImageDraw
import pystray


def create_tray_image(mode: str = "idle") -> Image.Image:
    """Duruma göre dinamik tepsi ikonu çizer."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    if mode == "blackout":
        bg = (15, 23, 42, 255)
        ring = (99, 102, 241, 255)
        accent = (129, 140, 248, 255)
    elif mode == "timer":
        bg = (30, 27, 46, 255)
        ring = (245, 158, 11, 255)
        accent = (251, 191, 36, 255)
    else:
        bg = (17, 24, 39, 255)
        ring = (59, 130, 246, 255)
        accent = (96, 165, 250, 255)

    draw.ellipse((4, 4, 60, 60), fill=bg, outline=ring, width=4)
    # Monitör çerçevesi
    draw.rounded_rectangle((16, 18, 48, 40), radius=4, outline=accent, width=3)
    draw.line((26, 45, 38, 45), fill=accent, width=3)
    draw.line((32, 40, 32, 45), fill=accent, width=3)
    return img


class TrayIconManager:
    """pystray arka plan simgesi ve menü olayları."""

    def __init__(
        self,
        on_show_window: Callable[[], None],
        on_toggle_blackout: Callable[[], None],
        on_toggle_keep_awake: Callable[[], None],
        on_quick_shutdown: Callable[[int], None],
        on_cancel_shutdown: Callable[[], None],
        on_lock_pc: Callable[[], None],
        on_exit: Callable[[], None],
    ) -> None:
        self._on_show_window = on_show_window
        self._on_toggle_blackout = on_toggle_blackout
        self._on_toggle_keep_awake = on_toggle_keep_awake
        self._on_quick_shutdown = on_quick_shutdown
        self._on_cancel_shutdown = on_cancel_shutdown
        self._on_lock_pc = on_lock_pc
        self._on_exit = on_exit

        self._keep_awake_state = False
        self._blackout_state = False
        self._timer_text = ""
        self._hotkey_label = "F9"
        self._icon: Optional[pystray.Icon] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._icon is not None:
            return
        menu = self._build_menu()
        self._icon = pystray.Icon(
            "EkranKontrol",
            create_tray_image("idle"),
            "EkranKontrol - Hazır",
            menu,
        )
        self._thread = threading.Thread(target=self._icon.run, name="TrayIconThread", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None

    def update_state(
        self,
        blackout_active: bool,
        keep_awake: bool,
        hotkey_label: str,
        timer_text: str = "",
    ) -> None:
        self._blackout_state = blackout_active
        self._keep_awake_state = keep_awake
        self._hotkey_label = hotkey_label
        self._timer_text = timer_text

        if self._icon is None:
            return

        if blackout_active:
            mode = "blackout"
            title = f"EkranKontrol • Ekranlar Karartıldı ({hotkey_label})"
        elif timer_text:
            mode = "timer"
            title = f"EkranKontrol • {timer_text}"
        else:
            mode = "idle"
            title = f"EkranKontrol • Kısayol: {hotkey_label}"

        try:
            self._icon.icon = create_tray_image(mode)
            self._icon.title = title[:127]
            self._icon.menu = self._build_menu()
            self._icon.update_menu()
        except Exception:
            pass

    def _build_menu(self) -> pystray.Menu:
        blackout_label = (
            f"Ekranları Aç ({self._hotkey_label})"
            if self._blackout_state
            else f"Ekranları Karart ({self._hotkey_label})"
        )
        quick_menu = pystray.Menu(
            pystray.MenuItem("30 Dakika Sonra Kapat", lambda _i, _m: self._on_quick_shutdown(30)),
            pystray.MenuItem("1 Saat Sonra Kapat", lambda _i, _m: self._on_quick_shutdown(60)),
            pystray.MenuItem("2 Saat Sonra Kapat", lambda _i, _m: self._on_quick_shutdown(120)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Zamanlayıcıyı İptal Et",
                lambda _i, _m: self._on_cancel_shutdown(),
                enabled=bool(self._timer_text),
            ),
        )
        return pystray.Menu(
            pystray.MenuItem("Pencereyi Göster", lambda _i, _m: self._on_show_window(), default=True),
            pystray.MenuItem(blackout_label, lambda _i, _m: self._on_toggle_blackout()),
            pystray.MenuItem(
                "Uyanık Tut (Uyku Engelleyici)",
                lambda _i, _m: self._on_toggle_keep_awake(),
                checked=lambda _item: self._keep_awake_state,
            ),
            pystray.MenuItem("Otomatik Kapatma", quick_menu),
            pystray.MenuItem("Bilgisayarı Kilitle", lambda _i, _m: self._on_lock_pc()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Çıkış", lambda _i, _m: self._on_exit()),
        )
