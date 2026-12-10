"""Uygulama yapılandırma yönetimi (JSON kalıcı ayarlar)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = BASE_DIR / "config.json"


@dataclass
class HotkeyConfig:
    """Global kısayol tuşu tanımı."""

    vk: int = 0x78  # VK_F9
    ctrl: bool = False
    alt: bool = False
    shift: bool = False
    label: str = "F9"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "HotkeyConfig":
        if not isinstance(data, dict):
            return cls()
        return cls(
            vk=int(data.get("vk", 0x78)),
            ctrl=bool(data.get("ctrl", False)),
            alt=bool(data.get("alt", False)),
            shift=bool(data.get("shift", False)),
            label=str(data.get("label", "F9")),
        )


@dataclass
class AppConfig:
    """Uygulama genel ayarları."""

    # Ekran karartma ayarları
    blackout_hotkey: HotkeyConfig = field(
        default_factory=lambda: HotkeyConfig(vk=0x78, ctrl=False, alt=False, shift=False, label="F9")
    )
    strict_lock: bool = True
    blackout_opacity: float = 1.0  # 0.50 - 1.00
    hide_cursor: bool = True
    mute_on_blackout: bool = False
    show_unlock_hint: bool = True

    # Ek kısayollar
    lock_hotkey_enabled: bool = False
    lock_hotkey: HotkeyConfig = field(
        default_factory=lambda: HotkeyConfig(vk=0x79, ctrl=True, alt=True, shift=False, label="Ctrl+Alt+F10")
    )
    mute_hotkey_enabled: bool = False
    mute_hotkey: HotkeyConfig = field(
        default_factory=lambda: HotkeyConfig(vk=0x7A, ctrl=True, alt=True, shift=False, label="Ctrl+Alt+F11")
    )

    # Hareketsizlik (Idle) otomasyonu
    idle_blackout_enabled: bool = False
    idle_blackout_minutes: int = 15
    idle_power_enabled: bool = False
    idle_power_minutes: int = 60
    idle_power_action: str = "sleep"  # sleep | shutdown | hibernate

    # Otomatik kapatma / zamanlayıcı tercihleri
    scheduler_mode: str = "clock"  # clock | countdown
    scheduler_hour: int = 2
    scheduler_minute: int = 0
    scheduler_countdown_hours: int = 1
    scheduler_countdown_minutes: int = 0
    scheduler_action: str = "shutdown"  # shutdown | restart | sleep | hibernate | lock | blackout
    scheduler_warn_before: bool = True
    scheduler_daily_repeat: bool = False

    # Genel / Sistem ayarları
    minimize_to_tray_on_close: bool = True
    start_minimized: bool = False
    autostart_windows: bool = False
    keep_awake_default: bool = False

    def clamp(self) -> "AppConfig":
        """Sayısal ve enum değerlerini geçerli aralıklara çeker."""
        self.blackout_opacity = max(0.4, min(1.0, float(self.blackout_opacity)))
        self.idle_blackout_minutes = max(1, min(720, int(self.idle_blackout_minutes)))
        self.idle_power_minutes = max(1, min(1440, int(self.idle_power_minutes)))
        self.scheduler_hour = max(0, min(23, int(self.scheduler_hour)))
        self.scheduler_minute = max(0, min(59, int(self.scheduler_minute)))
        self.scheduler_countdown_hours = max(0, min(72, int(self.scheduler_countdown_hours)))
        self.scheduler_countdown_minutes = max(0, min(59, int(self.scheduler_countdown_minutes)))
        if self.scheduler_mode not in {"clock", "countdown"}:
            self.scheduler_mode = "clock"
        if self.scheduler_action not in {"shutdown", "restart", "sleep", "hibernate", "lock", "blackout"}:
            self.scheduler_action = "shutdown"
        if self.idle_power_action not in {"sleep", "shutdown", "hibernate"}:
            self.idle_power_action = "sleep"
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AppConfig":
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        cfg = cls(
            blackout_hotkey=HotkeyConfig.from_dict(data.get("blackout_hotkey")),
            strict_lock=bool(data.get("strict_lock", defaults.strict_lock)),
            blackout_opacity=float(data.get("blackout_opacity", defaults.blackout_opacity)),
            hide_cursor=bool(data.get("hide_cursor", defaults.hide_cursor)),
            mute_on_blackout=bool(data.get("mute_on_blackout", defaults.mute_on_blackout)),
            show_unlock_hint=bool(data.get("show_unlock_hint", defaults.show_unlock_hint)),
            lock_hotkey_enabled=bool(data.get("lock_hotkey_enabled", defaults.lock_hotkey_enabled)),
            lock_hotkey=HotkeyConfig.from_dict(
                data.get("lock_hotkey", asdict(defaults.lock_hotkey))
            ),
            mute_hotkey_enabled=bool(data.get("mute_hotkey_enabled", defaults.mute_hotkey_enabled)),
            mute_hotkey=HotkeyConfig.from_dict(
                data.get("mute_hotkey", asdict(defaults.mute_hotkey))
            ),
            idle_blackout_enabled=bool(data.get("idle_blackout_enabled", defaults.idle_blackout_enabled)),
            idle_blackout_minutes=int(data.get("idle_blackout_minutes", defaults.idle_blackout_minutes)),
            idle_power_enabled=bool(data.get("idle_power_enabled", defaults.idle_power_enabled)),
            idle_power_minutes=int(data.get("idle_power_minutes", defaults.idle_power_minutes)),
            idle_power_action=str(data.get("idle_power_action", defaults.idle_power_action)),
            scheduler_mode=str(data.get("scheduler_mode", defaults.scheduler_mode)),
            scheduler_hour=int(data.get("scheduler_hour", defaults.scheduler_hour)),
            scheduler_minute=int(data.get("scheduler_minute", defaults.scheduler_minute)),
            scheduler_countdown_hours=int(
                data.get("scheduler_countdown_hours", defaults.scheduler_countdown_hours)
            ),
            scheduler_countdown_minutes=int(
                data.get("scheduler_countdown_minutes", defaults.scheduler_countdown_minutes)
            ),
            scheduler_action=str(data.get("scheduler_action", defaults.scheduler_action)),
            scheduler_warn_before=bool(data.get("scheduler_warn_before", defaults.scheduler_warn_before)),
            scheduler_daily_repeat=bool(data.get("scheduler_daily_repeat", defaults.scheduler_daily_repeat)),
            minimize_to_tray_on_close=bool(
                data.get("minimize_to_tray_on_close", defaults.minimize_to_tray_on_close)
            ),
            start_minimized=bool(data.get("start_minimized", defaults.start_minimized)),
            autostart_windows=bool(data.get("autostart_windows", defaults.autostart_windows)),
            keep_awake_default=bool(data.get("keep_awake_default", defaults.keep_awake_default)),
        )
        return cfg.clamp()


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    """JSON dosyasından ayarları yükler; yoksa veya bozuksa varsayılanı döner."""
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return AppConfig.from_dict(raw)
    except (OSError, ValueError, TypeError):
        return AppConfig()


def save_config(config: AppConfig, path: Path = DEFAULT_CONFIG_PATH) -> None:
    """Ayarları JSON dosyasına güvenli şekilde kaydeder."""
    config.clamp()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(config.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(path)
