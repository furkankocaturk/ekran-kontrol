"""EkranKontrol ana grafik arayüzü (CustomTkinter)."""

from __future__ import annotations

import ctypes
from datetime import datetime, timedelta
import tkinter as tk
from tkinter import messagebox
from typing import Optional

import customtkinter as ctk
import psutil

from .config import DEFAULT_CONFIG_PATH, AppConfig, HotkeyConfig, load_config, save_config
from .hotkey_manager import GlobalHotkeyListener
from .power_scheduler import ACTION_LABELS, PowerScheduler, ScheduledTask, format_duration
from .screen_blackout import ScreenBlackoutManager
from .tray_icon import TrayIconManager
from .win32_api import (
    AudioController,
    build_autostart_command,
    cancel_system_shutdown,
    execute_power_action,
    get_idle_seconds,
    get_monitors,
    get_uptime_seconds,
    is_autostart_enabled,
    lock_workstation,
    set_autostart,
    set_dark_titlebar,
    set_keep_awake,
    turn_off_monitors_dpms,
)


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

ACTION_TEXT_TO_KEY = {label: key for key, label in ACTION_LABELS.items()}
IDLE_POWER_LABELS = {
    "sleep": "Uyku Modu",
    "shutdown": "Bilgisayarı Kapat",
    "hibernate": "Hazırda Beklet",
}
IDLE_POWER_TEXT_TO_KEY = {label: key for key, label in IDLE_POWER_LABELS.items()}


def _apply_dark_titlebar(window: tk.Misc) -> None:
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        set_dark_titlebar(hwnd)
    except Exception:
        pass


class ShutdownWarningDialog(ctk.CTkToplevel):
    """Otomatik güç eyleminden 60 saniye önce açılan iptal/erteleme penceresi."""

    def __init__(
        self,
        parent: "EkranKontrolApp",
        action_label: str,
        remaining_seconds: int,
        on_snooze: callable,
        on_cancel: callable,
        on_now: callable,
    ) -> None:
        super().__init__(parent)
        self.title("EkranKontrol • Güç İşlemi Uyarısı")
        self.geometry("430x230")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.configure(fg_color="#0F172A")
        self.after(30, lambda: _apply_dark_titlebar(self))

        self._on_snooze = on_snooze
        self._on_cancel = on_cancel
        self._on_now = on_now

        self.protocol("WM_DELETE_WINDOW", self._handle_snooze)

        container = ctk.CTkFrame(self, fg_color="#1E293B", corner_radius=14)
        container.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            container,
            text=f"Planlanan İşlem: {action_label}",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color="#F8FAFC",
        ).pack(pady=(16, 4))

        self._countdown_label = ctk.CTkLabel(
            container,
            text=f"{remaining_seconds} saniye içinde uygulanacak",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color="#FBBF24",
        )
        self._countdown_label.pack(pady=(4, 6))

        ctk.CTkLabel(
            container,
            text="Çalışmaya devam ediyorsanız erteleyebilir veya iptal edebilirsiniz.",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        ).pack(pady=(0, 14))

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 12))
        btn_row.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkButton(
            btn_row,
            text="+15 dk Ertele",
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            command=self._handle_snooze,
        ).grid(row=0, column=0, padx=4, sticky="ew")

        ctk.CTkButton(
            btn_row,
            text="İptal Et",
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self._handle_cancel,
        ).grid(row=0, column=1, padx=4, sticky="ew")

        ctk.CTkButton(
            btn_row,
            text="Şimdi Uygula",
            fg_color="#334155",
            hover_color="#475569",
            command=self._handle_now,
        ).grid(row=0, column=2, padx=4, sticky="ew")

    def update_remaining(self, seconds: int) -> None:
        if self.winfo_exists():
            self._countdown_label.configure(text=f"{max(0, seconds)} saniye içinde uygulanacak")

    def _handle_snooze(self) -> None:
        self._on_snooze()
        self.destroy()

    def _handle_cancel(self) -> None:
        self._on_cancel()
        self.destroy()

    def _handle_now(self) -> None:
        self._on_now()
        self.destroy()


class EkranKontrolApp(ctk.CTk):
    """EkranKontrol ana uygulama penceresi ve koordinatörü."""

    def __init__(self, start_minimized: bool = False) -> None:
        super().__init__()

        self.config_data: AppConfig = load_config()
        self.audio = AudioController()
        self.blackout = ScreenBlackoutManager(self, audio=self.audio)
        self.scheduler = PowerScheduler()
        self.hotkeys = GlobalHotkeyListener(on_trigger=self._on_hotkey_thread)

        self._keep_awake_active = False
        self._keep_awake_until: Optional[datetime] = None
        self._capturing_slot: Optional[str] = None
        self._idle_blackout_fired = False
        self._idle_power_fired = False
        self._warning_dialog: Optional[ShutdownWarningDialog] = None
        self._exiting = False

        self.title("EkranKontrol • Akıllı Ekran Karartma & PC Güç Merkezi")
        self.geometry("880x680")
        self.minsize(780, 600)
        self.configure(fg_color="#0B1120")
        self.after(40, lambda: _apply_dark_titlebar(self))
        self.protocol("WM_DELETE_WINDOW", self._on_close_requested)

        self._build_ui()
        self._sync_hotkey_registrations()
        self.hotkeys.start()

        self.tray = TrayIconManager(
            on_show_window=lambda: self.after(0, self.show_main_window),
            on_toggle_blackout=lambda: self.after(0, self.toggle_blackout),
            on_toggle_keep_awake=lambda: self.after(0, self.toggle_keep_awake),
            on_quick_shutdown=lambda mins: self.after(0, lambda: self.start_quick_shutdown(mins)),
            on_cancel_shutdown=lambda: self.after(0, self.cancel_scheduler),
            on_lock_pc=lambda: self.after(0, lock_workstation),
            on_exit=lambda: self.after(0, self.quit_app),
        )
        self.tray.start()

        if self.config_data.keep_awake_default:
            self._set_keep_awake(True, duration_hours=0)

        if start_minimized or self.config_data.start_minimized:
            self.withdraw()

        self.after(1000, self._tick_loop)
        self._refresh_monitors_view()
        self._refresh_system_metrics()
        self._sync_status_ui()

    # ------------------------------------------------------------------ UI İnşası
    def _build_ui(self) -> None:
        # Üst Başlık Çubuğu
        header = ctk.CTkFrame(self, fg_color="#111827", corner_radius=14, height=68)
        header.pack(fill="x", padx=16, pady=(14, 10))
        header.pack_propagate(False)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left", padx=16, pady=10)

        ctk.CTkLabel(
            title_box,
            text="EkranKontrol",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color="#F8FAFC",
        ).pack(anchor="w")

        self._header_sub_label = ctk.CTkLabel(
            title_box,
            text="Çoklu monitör karartma, otomatik kapatma ve PC araçları",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        )
        self._header_sub_label.pack(anchor="w")

        header_actions = ctk.CTkFrame(header, fg_color="transparent")
        header_actions.pack(side="right", padx=14)

        self._header_awake_btn = ctk.CTkButton(
            header_actions,
            text="Uyanık Tut: Kapalı",
            width=145,
            height=34,
            fg_color="#1E293B",
            hover_color="#334155",
            command=self.toggle_keep_awake,
        )
        self._header_awake_btn.pack(side="left", padx=6)

        self._header_blackout_btn = ctk.CTkButton(
            header_actions,
            text=f"Ekranları Karart ({self.config_data.blackout_hotkey.label})",
            width=195,
            height=34,
            fg_color="#4F46E5",
            hover_color="#4338CA",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.toggle_blackout,
        )
        self._header_blackout_btn.pack(side="left", padx=4)

        # Sekme Görünümü
        self._tabs = ctk.CTkTabview(
            self,
            fg_color="#111827",
            segmented_button_fg_color="#1E293B",
            segmented_button_selected_color="#2563EB",
            segmented_button_selected_hover_color="#1D4ED8",
            segmented_button_unselected_color="#1E293B",
            segmented_button_unselected_hover_color="#334155",
            corner_radius=14,
        )
        self._tabs.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        tab_blackout = self._tabs.add("Ekran Karartma")
        tab_power = self._tabs.add("Otomatik Kapatma")
        tab_tools = self._tabs.add("PC Araçları")
        tab_settings = self._tabs.add("Ayarlar")

        self._build_blackout_tab(tab_blackout)
        self._build_power_tab(tab_power)
        self._build_tools_tab(tab_tools)
        self._build_settings_tab(tab_settings)

        # Alt Durum Çubuğu
        footer = ctk.CTkFrame(self, fg_color="#111827", corner_radius=10, height=38)
        footer.pack(fill="x", padx=16, pady=(0, 12))
        footer.pack_propagate(False)

        self._status_left = ctk.CTkLabel(
            footer,
            text="Hazır",
            font=ctk.CTkFont(size=12),
            text_color="#CBD5E1",
        )
        self._status_left.pack(side="left", padx=14)

        self._status_right = ctk.CTkLabel(
            footer,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        )
        self._status_right.pack(side="right", padx=14)

    def _card(self, parent: tk.Misc, title: str, subtitle: str = "") -> ctk.CTkFrame:
        card = ctk.CTkFrame(parent, fg_color="#1E293B", corner_radius=12)
        card.pack(fill="x", padx=6, pady=7)
        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(
            hdr,
            text=title,
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color="#F8FAFC",
        ).pack(anchor="w")
        if subtitle:
            ctk.CTkLabel(
                hdr,
                text=subtitle,
                font=ctk.CTkFont(size=12),
                text_color="#94A3B8",
            ).pack(anchor="w", pady=(2, 0))
        return card

    def _build_blackout_tab(self, parent: tk.Misc) -> None:
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        # Kısayol Kartı
        hk_card = self._card(
            scroll,
            "Karartma Kısayol Tuşu",
            "Seçtiğiniz tuşa basınca tüm ekranlar kararır; aynı tuşa tekrar basmadan kesinlikle açılmaz.",
        )
        hk_row = ctk.CTkFrame(hk_card, fg_color="transparent")
        hk_row.pack(fill="x", padx=16, pady=(4, 14))

        self._blackout_hk_badge = ctk.CTkLabel(
            hk_row,
            text=self.config_data.blackout_hotkey.label,
            width=180,
            height=42,
            fg_color="#0F172A",
            corner_radius=10,
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color="#818CF8",
        )
        self._blackout_hk_badge.pack(side="left", padx=(0, 10))

        self._blackout_capture_btn = ctk.CTkButton(
            hk_row,
            text="Tuş Belirle",
            width=140,
            height=40,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            command=lambda: self._begin_capture("blackout"),
        )
        self._blackout_capture_btn.pack(side="left", padx=4)

        ctk.CTkButton(
            hk_row,
            text="Varsayılan (F9)",
            width=130,
            height=40,
            fg_color="#334155",
            hover_color="#475569",
            command=self._reset_blackout_hotkey,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            hk_row,
            text="Şimdi Karart",
            width=140,
            height=40,
            fg_color="#4F46E5",
            hover_color="#4338CA",
            font=ctk.CTkFont(weight="bold"),
            command=self.toggle_blackout,
        ).pack(side="right")

        # Davranış Seçenekleri Kartı
        opt_card = self._card(
            scroll,
            "Karartma Davranışı ve Kilit Güvenliği",
            "Ekranlar karartıldığında uygulanacak koruma ve konfor ayarları.",
        )
        opt_body = ctk.CTkFrame(opt_card, fg_color="transparent")
        opt_body.pack(fill="x", padx=16, pady=(4, 14))

        self._strict_lock_var = ctk.BooleanVar(value=self.config_data.strict_lock)
        ctk.CTkSwitch(
            opt_body,
            text="Katı Kilit Modu (Fare tıklaması, Esc, Win ve Alt+Tab ekranı açamaz)",
            variable=self._strict_lock_var,
            command=self._save_blackout_options,
        ).pack(anchor="w", pady=5)

        self._hide_cursor_var = ctk.BooleanVar(value=self.config_data.hide_cursor)
        ctk.CTkSwitch(
            opt_body,
            text="Karartma sırasında fare imlecini gizle",
            variable=self._hide_cursor_var,
            command=self._save_blackout_options,
        ).pack(anchor="w", pady=5)

        self._mute_on_blackout_var = ctk.BooleanVar(value=self.config_data.mute_on_blackout)
        ctk.CTkSwitch(
            opt_body,
            text="Ekran karardığında sesi otomatik kapat (açılınca eski haline döndür)",
            variable=self._mute_on_blackout_var,
            command=self._save_blackout_options,
        ).pack(anchor="w", pady=5)

        self._show_hint_var = ctk.BooleanVar(value=self.config_data.show_unlock_hint)
        ctk.CTkSwitch(
            opt_body,
            text="Karartma başlangıcında açma tuşu ipucunu 1.8 sn göster",
            variable=self._show_hint_var,
            command=self._save_blackout_options,
        ).pack(anchor="w", pady=5)

        # Opaklık Slider
        op_row = ctk.CTkFrame(opt_body, fg_color="transparent")
        op_row.pack(fill="x", pady=(10, 4))
        self._opacity_label = ctk.CTkLabel(
            op_row,
            text=f"Karartma Seviyesi: %{int(round(self.config_data.blackout_opacity * 100))}",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self._opacity_label.pack(side="left")
        self._opacity_slider = ctk.CTkSlider(
            op_row,
            from_=0.40,
            to=1.0,
            number_of_steps=60,
            width=280,
            command=self._on_opacity_change,
        )
        self._opacity_slider.set(self.config_data.blackout_opacity)
        self._opacity_slider.pack(side="right")

        # Hareketsizlikte Otomatik Karartma
        idle_card = self._card(
            scroll,
            "Hareketsizlikte Otomatik Karartma",
            "Belirli süre fare veya klavyeye dokunulmazsa ekranları otomatik karartır.",
        )
        idle_row = ctk.CTkFrame(idle_card, fg_color="transparent")
        idle_row.pack(fill="x", padx=16, pady=(4, 14))

        self._idle_blackout_var = ctk.BooleanVar(value=self.config_data.idle_blackout_enabled)
        ctk.CTkSwitch(
            idle_row,
            text="Hareketsizlikte otomatik karart",
            variable=self._idle_blackout_var,
            command=self._save_idle_options,
        ).pack(side="left")

        ctk.CTkLabel(idle_row, text="Süre (dk):").pack(side="left", padx=(24, 6))
        self._idle_blackout_mins_entry = ctk.CTkEntry(idle_row, width=70)
        self._idle_blackout_mins_entry.insert(0, str(self.config_data.idle_blackout_minutes))
        self._idle_blackout_mins_entry.pack(side="left")
        ctk.CTkButton(
            idle_row,
            text="Uygula",
            width=80,
            fg_color="#334155",
            hover_color="#475569",
            command=self._save_idle_options,
        ).pack(side="left", padx=8)

        # Monitör Listesi Kartı
        mon_card = self._card(
            scroll,
            "Algılanan Monitörler",
            "Karartma etkinleştirildiğinde aşağıdaki tüm ekranlar aynı anda kapatılır.",
        )
        mon_hdr_btn_row = ctk.CTkFrame(mon_card, fg_color="transparent")
        mon_hdr_btn_row.pack(fill="x", padx=16, pady=(0, 12))
        self._monitors_info_label = ctk.CTkLabel(
            mon_hdr_btn_row,
            text="Monitörler taranıyor...",
            justify="left",
            font=ctk.CTkFont(size=12),
            text_color="#CBD5E1",
        )
        self._monitors_info_label.pack(side="left", anchor="w")
        ctk.CTkButton(
            mon_hdr_btn_row,
            text="Yenile",
            width=85,
            fg_color="#334155",
            hover_color="#475569",
            command=self._refresh_monitors_view,
        ).pack(side="right")

    def _build_power_tab(self, parent: tk.Misc) -> None:
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        # Canlı Sayaç Kartı
        live_card = self._card(
            scroll,
            "Aktif Kapatma Zamanlayıcısı",
            "Planlanan güç işlemi burada canlı geri sayım olarak takip edilir.",
        )
        live_row = ctk.CTkFrame(live_card, fg_color="transparent")
        live_row.pack(fill="x", padx=16, pady=(4, 14))

        left_live = ctk.CTkFrame(live_row, fg_color="transparent")
        left_live.pack(side="left", fill="x", expand=True)
        self._timer_big_label = ctk.CTkLabel(
            left_live,
            text="Zamanlayıcı Pasif",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color="#94A3B8",
        )
        self._timer_big_label.pack(anchor="w")
        self._timer_detail_label = ctk.CTkLabel(
            left_live,
            text="Aşağıdan saat veya geri sayım seçip zamanlayıcıyı başlatabilirsiniz.",
            font=ctk.CTkFont(size=12),
            text_color="#64748B",
        )
        self._timer_detail_label.pack(anchor="w")

        self._snooze_btn = ctk.CTkButton(
            live_row,
            text="+15 dk Ertele",
            width=115,
            fg_color="#334155",
            hover_color="#475569",
            state="disabled",
            command=lambda: self._snooze_scheduler(15),
        )
        self._snooze_btn.pack(side="right", padx=(6, 0))

        self._cancel_timer_btn = ctk.CTkButton(
            live_row,
            text="İptal Et",
            width=105,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            state="disabled",
            command=self.cancel_scheduler,
        )
        self._cancel_timer_btn.pack(side="right", padx=6)

        # Zamanlama Ayarları Kartı
        cfg_card = self._card(
            scroll,
            "Saat ve Geri Sayım Ayarı",
            "İster net bir saat (örn. 02:30), ister belirli bir dakika/saat sonrası için planlayın.",
        )
        cfg_body = ctk.CTkFrame(cfg_card, fg_color="transparent")
        cfg_body.pack(fill="x", padx=16, pady=(4, 14))

        self._sched_mode_seg = ctk.CTkSegmentedButton(
            cfg_body,
            values=["Belirli Saat", "Geri Sayım"],
            command=self._on_sched_mode_change,
        )
        self._sched_mode_seg.set(
            "Belirli Saat" if self.config_data.scheduler_mode == "clock" else "Geri Sayım"
        )
        self._sched_mode_seg.pack(anchor="w", pady=(0, 12))

        # Saat Ayarı Satırı
        self._clock_frame = ctk.CTkFrame(cfg_body, fg_color="#0F172A", corner_radius=10)
        clock_inner = ctk.CTkFrame(self._clock_frame, fg_color="transparent")
        clock_inner.pack(fill="x", padx=12, pady=10)

        ctk.CTkLabel(clock_inner, text="Saat:").pack(side="left", padx=(0, 6))
        self._hour_combo = ctk.CTkComboBox(
            clock_inner,
            values=[f"{h:02d}" for h in range(24)],
            width=75,
        )
        self._hour_combo.set(f"{self.config_data.scheduler_hour:02d}")
        self._hour_combo.pack(side="left")

        ctk.CTkLabel(clock_inner, text=":").pack(side="left", padx=6)
        self._minute_combo = ctk.CTkComboBox(
            clock_inner,
            values=[f"{m:02d}" for m in range(60)],
            width=75,
        )
        self._minute_combo.set(f"{self.config_data.scheduler_minute:02d}")
        self._minute_combo.pack(side="left")

        for preset_h, preset_m in [(1, 0), (2, 0), (3, 0), (4, 0)]:
            ctk.CTkButton(
                clock_inner,
                text=f"{preset_h:02d}:{preset_m:02d}",
                width=62,
                height=28,
                fg_color="#1E293B",
                hover_color="#334155",
                command=lambda h=preset_h, m=preset_m: self._apply_clock_preset(h, m),
            ).pack(side="left", padx=(8 if preset_h == 1 else 4, 0))

        self._daily_repeat_var = ctk.BooleanVar(value=self.config_data.scheduler_daily_repeat)
        ctk.CTkSwitch(
            clock_inner,
            text="Her gün tekrarla",
            variable=self._daily_repeat_var,
        ).pack(side="right")

        # Geri Sayım Satırı
        self._countdown_frame = ctk.CTkFrame(cfg_body, fg_color="#0F172A", corner_radius=10)
        cd_inner = ctk.CTkFrame(self._countdown_frame, fg_color="transparent")
        cd_inner.pack(fill="x", padx=12, pady=10)

        ctk.CTkLabel(cd_inner, text="Saat:").pack(side="left", padx=(0, 6))
        self._cd_hours_entry = ctk.CTkEntry(cd_inner, width=60)
        self._cd_hours_entry.insert(0, str(self.config_data.scheduler_countdown_hours))
        self._cd_hours_entry.pack(side="left")

        ctk.CTkLabel(cd_inner, text="Dakika:").pack(side="left", padx=(12, 6))
        self._cd_mins_entry = ctk.CTkEntry(cd_inner, width=60)
        self._cd_mins_entry.insert(0, str(self.config_data.scheduler_countdown_minutes))
        self._cd_mins_entry.pack(side="left")

        for label, mins in [("15 dk", 15), ("30 dk", 30), ("1 sa", 60), ("2 sa", 120), ("4 sa", 240)]:
            ctk.CTkButton(
                cd_inner,
                text=label,
                width=58,
                height=28,
                fg_color="#1E293B",
                hover_color="#334155",
                command=lambda m=mins: self._apply_countdown_preset(m),
            ).pack(side="left", padx=(10 if mins == 15 else 4, 0))

        self._on_sched_mode_change(self._sched_mode_seg.get())

        # Eylem & Başlat Satırı
        action_row = ctk.CTkFrame(cfg_body, fg_color="transparent")
        action_row.pack(fill="x", pady=(12, 6))

        ctk.CTkLabel(action_row, text="Yapılacak İşlem:").pack(side="left", padx=(0, 8))
        self._action_combo = ctk.CTkComboBox(
            action_row,
            values=list(ACTION_LABELS.values()),
            width=200,
        )
        self._action_combo.set(ACTION_LABELS.get(self.config_data.scheduler_action, "Bilgisayarı Kapat"))
        self._action_combo.pack(side="left")

        self._warn_before_var = ctk.BooleanVar(value=self.config_data.scheduler_warn_before)
        ctk.CTkSwitch(
            action_row,
            text="60 sn önce uyarı penceresi göster",
            variable=self._warn_before_var,
        ).pack(side="left", padx=18)

        ctk.CTkButton(
            action_row,
            text="Zamanlayıcıyı Başlat",
            width=180,
            height=38,
            fg_color="#16A34A",
            hover_color="#15803D",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._start_scheduler_from_ui,
        ).pack(side="right")

        # Hareketsizlik Güç Zamanlayıcısı
        idle_pwr_card = self._card(
            scroll,
            "Hareketsizlikte Otomatik Güç Tasarrufu",
            "Bilgisayar uzun süre boşta kalırsa otomatik uyku veya kapatma uygular.",
        )
        ip_row = ctk.CTkFrame(idle_pwr_card, fg_color="transparent")
        ip_row.pack(fill="x", padx=16, pady=(4, 14))

        self._idle_power_var = ctk.BooleanVar(value=self.config_data.idle_power_enabled)
        ctk.CTkSwitch(
            ip_row,
            text="Etkinleştir",
            variable=self._idle_power_var,
            command=self._save_idle_options,
        ).pack(side="left")

        ctk.CTkLabel(ip_row, text="Boşta kalma (dk):").pack(side="left", padx=(16, 6))
        self._idle_power_mins_entry = ctk.CTkEntry(ip_row, width=70)
        self._idle_power_mins_entry.insert(0, str(self.config_data.idle_power_minutes))
        self._idle_power_mins_entry.pack(side="left")

        self._idle_power_action_combo = ctk.CTkComboBox(
            ip_row,
            values=list(IDLE_POWER_LABELS.values()),
            width=170,
        )
        self._idle_power_action_combo.set(
            IDLE_POWER_LABELS.get(self.config_data.idle_power_action, "Uyku Modu")
        )
        self._idle_power_action_combo.pack(side="left", padx=10)

        ctk.CTkButton(
            ip_row,
            text="Kaydet",
            width=85,
            fg_color="#334155",
            hover_color="#475569",
            command=self._save_idle_options,
        ).pack(side="left")

    def _build_tools_tab(self, parent: tk.Misc) -> None:
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        # Uyanık Tut (Caffeine)
        awake_card = self._card(
            scroll,
            "Uyanık Tut (Uyku & Ekran Koruyucu Engelleyici)",
            "İndirme, render veya uzun işlemlerde bilgisayarın uykuya geçmesini engeller.",
        )
        awake_row = ctk.CTkFrame(awake_card, fg_color="transparent")
        awake_row.pack(fill="x", padx=16, pady=(4, 14))

        self._awake_status_label = ctk.CTkLabel(
            awake_row,
            text="Durum: Kapalı",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#94A3B8",
        )
        self._awake_status_label.pack(side="left")

        for label, hrs in [("Süresiz Aç", 0), ("1 Saat", 1), ("2 Saat", 2), ("4 Saat", 4)]:
            ctk.CTkButton(
                awake_row,
                text=label,
                width=92,
                fg_color="#2563EB" if hrs == 0 else "#334155",
                hover_color="#1D4ED8" if hrs == 0 else "#475569",
                command=lambda h=hrs: self._set_keep_awake(True, duration_hours=h),
            ).pack(side="right", padx=4)

        ctk.CTkButton(
            awake_row,
            text="Kapat",
            width=80,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=lambda: self._set_keep_awake(False),
        ).pack(side="right", padx=4)

        # Hızlı PC Eylemleri
        quick_card = self._card(
            scroll,
            "Hızlı Sistem ve Güç Kontrolleri",
            "Tek tıkla sık kullanılan Windows güç ve ses işlemleri.",
        )
        quick_grid = ctk.CTkFrame(quick_card, fg_color="transparent")
        quick_grid.pack(fill="x", padx=16, pady=(4, 14))
        quick_grid.grid_columnconfigure((0, 1, 2, 3), weight=1)

        ctk.CTkButton(
            quick_grid,
            text="Bilgisayarı Kilitle",
            height=42,
            fg_color="#334155",
            hover_color="#475569",
            command=lock_workstation,
        ).grid(row=0, column=0, padx=5, sticky="ew")

        ctk.CTkButton(
            quick_grid,
            text="Monitör Gücünü Kapat",
            height=42,
            fg_color="#334155",
            hover_color="#475569",
            command=lambda: self.after(300, turn_off_monitors_dpms),
        ).grid(row=0, column=1, padx=5, sticky="ew")

        ctk.CTkButton(
            quick_grid,
            text="Uyku Moduna Al",
            height=42,
            fg_color="#334155",
            hover_color="#475569",
            command=lambda: self._confirm_and_run_power("sleep"),
        ).grid(row=0, column=2, padx=5, sticky="ew")

        self._mute_toggle_btn = ctk.CTkButton(
            quick_grid,
            text="Sesi Kapat / Aç",
            height=42,
            fg_color="#334155",
            hover_color="#475569",
            command=self._toggle_audio_mute,
        )
        self._mute_toggle_btn.grid(row=0, column=3, padx=5, sticky="ew")

        # Ek Kısayol Tuşları
        extra_hk_card = self._card(
            scroll,
            "Ek Global Kısayollar",
            "İsteğe bağlı olarak kilitleme ve ses kapatma için de global kısayol atayabilirsiniz.",
        )
        extra_body = ctk.CTkFrame(extra_hk_card, fg_color="transparent")
        extra_body.pack(fill="x", padx=16, pady=(4, 14))

        # Kilitleme kısayolu
        row_l = ctk.CTkFrame(extra_body, fg_color="transparent")
        row_l.pack(fill="x", pady=4)
        self._lock_hk_enabled_var = ctk.BooleanVar(value=self.config_data.lock_hotkey_enabled)
        ctk.CTkSwitch(
            row_l,
            text="Bilgisayarı Kilitle Kısayolu:",
            width=230,
            variable=self._lock_hk_enabled_var,
            command=self._save_extra_hotkeys,
        ).pack(side="left")
        self._lock_hk_label = ctk.CTkLabel(
            row_l,
            text=self.config_data.lock_hotkey.label,
            width=150,
            height=32,
            fg_color="#0F172A",
            corner_radius=8,
        )
        self._lock_hk_label.pack(side="left", padx=8)
        self._lock_capture_btn = ctk.CTkButton(
            row_l,
            text="Tuş Belirle",
            width=110,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            command=lambda: self._begin_capture("lock"),
        )
        self._lock_capture_btn.pack(side="left")

        # Ses kısayolu
        row_m = ctk.CTkFrame(extra_body, fg_color="transparent")
        row_m.pack(fill="x", pady=4)
        self._mute_hk_enabled_var = ctk.BooleanVar(value=self.config_data.mute_hotkey_enabled)
        ctk.CTkSwitch(
            row_m,
            text="Sesi Kapat / Aç Kısayolu:",
            width=230,
            variable=self._mute_hk_enabled_var,
            command=self._save_extra_hotkeys,
        ).pack(side="left")
        self._mute_hk_label = ctk.CTkLabel(
            row_m,
            text=self.config_data.mute_hotkey.label,
            width=150,
            height=32,
            fg_color="#0F172A",
            corner_radius=8,
        )
        self._mute_hk_label.pack(side="left", padx=8)
        self._mute_capture_btn = ctk.CTkButton(
            row_m,
            text="Tuş Belirle",
            width=110,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            command=lambda: self._begin_capture("mute"),
        )
        self._mute_capture_btn.pack(side="left")

        # Canlı Sistem Özeti
        sys_card = self._card(
            scroll,
            "Canlı Sistem Özeti",
            "Anlık işlemci, bellek, açık kalma ve hareketsizlik verileri.",
        )
        self._sys_metrics_label = ctk.CTkLabel(
            sys_card,
            text="Ölçülüyor...",
            justify="left",
            font=ctk.CTkFont(size=13),
            text_color="#CBD5E1",
        )
        self._sys_metrics_label.pack(anchor="w", padx=16, pady=(2, 14))

    def _build_settings_tab(self, parent: tk.Misc) -> None:
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        gen_card = self._card(
            scroll,
            "Başlangıç ve Sistem Tepsisi Ayarları",
            "Uygulamanın arka planda sorunsuz çalışması için genel tercihler.",
        )
        gen_body = ctk.CTkFrame(gen_card, fg_color="transparent")
        gen_body.pack(fill="x", padx=16, pady=(4, 14))

        self._autostart_var = ctk.BooleanVar(value=is_autostart_enabled())
        ctk.CTkSwitch(
            gen_body,
            text="Windows açıldığında otomatik başlat",
            variable=self._autostart_var,
            command=self._toggle_autostart,
        ).pack(anchor="w", pady=6)

        self._start_minimized_var = ctk.BooleanVar(value=self.config_data.start_minimized)
        ctk.CTkSwitch(
            gen_body,
            text="Başlangıçta pencereyi gizleyip sistem tepsisinde başlat",
            variable=self._start_minimized_var,
            command=self._save_general_settings,
        ).pack(anchor="w", pady=6)

        self._minimize_on_close_var = ctk.BooleanVar(value=self.config_data.minimize_to_tray_on_close)
        ctk.CTkSwitch(
            gen_body,
            text="Kapat (X) düğmesine basınca çıkış yapma, tepsiye küçült",
            variable=self._minimize_on_close_var,
            command=self._save_general_settings,
        ).pack(anchor="w", pady=6)

        self._keep_awake_default_var = ctk.BooleanVar(value=self.config_data.keep_awake_default)
        ctk.CTkSwitch(
            gen_body,
            text="Uygulama açılışında 'Uyanık Tut' modunu otomatik etkinleştir",
            variable=self._keep_awake_default_var,
            command=self._save_general_settings,
        ).pack(anchor="w", pady=6)

        info_card = self._card(
            scroll,
            "Yapılandırma ve Güvenlik Notu",
            "Tüm ayarlar taşınabilir biçimde proje klasöründe saklanır.",
        )
        info_body = ctk.CTkFrame(info_card, fg_color="transparent")
        info_body.pack(fill="x", padx=16, pady=(4, 14))

        ctk.CTkLabel(
            info_body,
            text=f"Ayar Dosyası: {DEFAULT_CONFIG_PATH}",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            info_body,
            text="Not: Ekran karartma katı kilit modundayken belirlediğiniz tuşa tekrar basmadan açılmaz. "
                 "Acil durumlarda Windows'un çekirdek kısayolu Ctrl+Alt+Del her zaman erişilebilir kalır.",
            wraplength=760,
            justify="left",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        ).pack(anchor="w", pady=(0, 12))

        ctk.CTkButton(
            info_body,
            text="Tüm Ayarları Varsayılana Sıfırla",
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self._reset_all_settings,
        ).pack(anchor="w")

    # ------------------------------------------------------------------ Kısayol ve Karartma
    def _sync_hotkey_registrations(self) -> None:
        self.hotkeys.set_hotkey("blackout", self.config_data.blackout_hotkey)
        self.hotkeys.set_hotkey(
            "lock",
            self.config_data.lock_hotkey if self.config_data.lock_hotkey_enabled else None,
        )
        self.hotkeys.set_hotkey(
            "mute",
            self.config_data.mute_hotkey if self.config_data.mute_hotkey_enabled else None,
        )

    def _on_hotkey_thread(self, slot: str) -> None:
        self.after(0, lambda s=slot: self._handle_hotkey(s))

    def _handle_hotkey(self, slot: str) -> None:
        if slot == "blackout":
            self.toggle_blackout()
        elif slot == "lock":
            lock_workstation()
        elif slot == "mute":
            self._toggle_audio_mute()

    def _begin_capture(self, slot: str) -> None:
        self._capturing_slot = slot
        if slot == "blackout":
            self._blackout_capture_btn.configure(text="Tuşa Basın...", fg_color="#D97706")
        elif slot == "lock":
            self._lock_capture_btn.configure(text="Tuşa Basın...", fg_color="#D97706")
        elif slot == "mute":
            self._mute_capture_btn.configure(text="Tuşa Basın...", fg_color="#D97706")

        self.hotkeys.start_capture(
            lambda spec, s=slot: self.after(0, lambda: self._finish_capture(s, spec))
        )

    def _finish_capture(self, slot: str, spec: HotkeyConfig) -> None:
        self._capturing_slot = None
        if slot == "blackout":
            self.config_data.blackout_hotkey = spec
            self._blackout_hk_badge.configure(text=spec.label)
            self._blackout_capture_btn.configure(text="Tuş Belirle", fg_color="#2563EB")
            self._header_blackout_btn.configure(text=f"Ekranları Karart ({spec.label})")
        elif slot == "lock":
            self.config_data.lock_hotkey = spec
            self._lock_hk_label.configure(text=spec.label)
            self._lock_capture_btn.configure(text="Tuş Belirle", fg_color="#2563EB")
        elif slot == "mute":
            self.config_data.mute_hotkey = spec
            self._mute_hk_label.configure(text=spec.label)
            self._mute_capture_btn.configure(text="Tuş Belirle", fg_color="#2563EB")

        save_config(self.config_data)
        self._sync_hotkey_registrations()
        self._sync_status_ui()

    def _reset_blackout_hotkey(self) -> None:
        self.config_data.blackout_hotkey = HotkeyConfig(vk=0x78, ctrl=False, alt=False, shift=False, label="F9")
        self._blackout_hk_badge.configure(text="F9")
        self._header_blackout_btn.configure(text="Ekranları Karart (F9)")
        save_config(self.config_data)
        self._sync_hotkey_registrations()
        self._sync_status_ui()

    def toggle_blackout(self) -> None:
        if self.blackout.is_active:
            self.blackout.deactivate()
            self.hotkeys.set_strict_lock(False)
            self._header_blackout_btn.configure(
                text=f"Ekranları Karart ({self.config_data.blackout_hotkey.label})",
                fg_color="#4F46E5",
            )
        else:
            self.hotkeys.set_strict_lock(self.config_data.strict_lock)
            self.blackout.activate(
                opacity=self.config_data.blackout_opacity,
                hide_cursor=self.config_data.hide_cursor,
                mute_audio=self.config_data.mute_on_blackout,
                strict_lock=self.config_data.strict_lock,
                show_hint=self.config_data.show_unlock_hint,
                hotkey_label=self.config_data.blackout_hotkey.label,
            )
            self._header_blackout_btn.configure(
                text=f"Ekranları Aç ({self.config_data.blackout_hotkey.label})",
                fg_color="#059669",
            )
        self._sync_status_ui()

    def _on_opacity_change(self, val: float) -> None:
        self.config_data.blackout_opacity = round(float(val), 2)
        self._opacity_label.configure(text=f"Karartma Seviyesi: %{int(round(self.config_data.blackout_opacity * 100))}")
        save_config(self.config_data)

    def _save_blackout_options(self) -> None:
        self.config_data.strict_lock = self._strict_lock_var.get()
        self.config_data.hide_cursor = self._hide_cursor_var.get()
        self.config_data.mute_on_blackout = self._mute_on_blackout_var.get()
        self.config_data.show_unlock_hint = self._show_hint_var.get()
        save_config(self.config_data)

    def _save_extra_hotkeys(self) -> None:
        self.config_data.lock_hotkey_enabled = self._lock_hk_enabled_var.get()
        self.config_data.mute_hotkey_enabled = self._mute_hk_enabled_var.get()
        save_config(self.config_data)
        self._sync_hotkey_registrations()

    def _save_idle_options(self) -> None:
        self.config_data.idle_blackout_enabled = self._idle_blackout_var.get()
        self.config_data.idle_power_enabled = self._idle_power_var.get()
        try:
            self.config_data.idle_blackout_minutes = int(self._idle_blackout_mins_entry.get().strip())
        except ValueError:
            pass
        try:
            self.config_data.idle_power_minutes = int(self._idle_power_mins_entry.get().strip())
        except ValueError:
            pass
        self.config_data.idle_power_action = IDLE_POWER_TEXT_TO_KEY.get(
            self._idle_power_action_combo.get(), "sleep"
        )
        save_config(self.config_data)
        self._idle_blackout_mins_entry.delete(0, "end")
        self._idle_blackout_mins_entry.insert(0, str(self.config_data.idle_blackout_minutes))
        self._idle_power_mins_entry.delete(0, "end")
        self._idle_power_mins_entry.insert(0, str(self.config_data.idle_power_minutes))

    def _refresh_monitors_view(self) -> None:
        monitors = get_monitors()
        lines = []
        for idx, m in enumerate(monitors, start=1):
            tag = "Ana Ekran" if m.is_primary else "İkincil Ekran"
            lines.append(f"• Monitör {idx} ({tag}): {m.width}×{m.height}  (Konum: {m.x}, {m.y})")
        self._monitors_info_label.configure(text="\n".join(lines))
        self._header_sub_label.configure(
            text=f"{len(monitors)} monitör algılandı • Kısayol: {self.config_data.blackout_hotkey.label}"
        )

    # ------------------------------------------------------------------ Zamanlayıcı
    def _on_sched_mode_change(self, value: str) -> None:
        if value == "Belirli Saat":
            self._countdown_frame.pack_forget()
            self._clock_frame.pack(fill="x", pady=(0, 6))
        else:
            self._clock_frame.pack_forget()
            self._countdown_frame.pack(fill="x", pady=(0, 6))

    def _apply_clock_preset(self, hour: int, minute: int) -> None:
        self._hour_combo.set(f"{hour:02d}")
        self._minute_combo.set(f"{minute:02d}")

    def _apply_countdown_preset(self, total_minutes: int) -> None:
        hrs, mins = divmod(total_minutes, 60)
        self._cd_hours_entry.delete(0, "end")
        self._cd_hours_entry.insert(0, str(hrs))
        self._cd_mins_entry.delete(0, "end")
        self._cd_mins_entry.insert(0, str(mins))

    def _start_scheduler_from_ui(self) -> None:
        mode = "clock" if self._sched_mode_seg.get() == "Belirli Saat" else "countdown"
        action = ACTION_TEXT_TO_KEY.get(self._action_combo.get(), "shutdown")
        warn_before = self._warn_before_var.get()
        daily_repeat = self._daily_repeat_var.get()

        self.config_data.scheduler_mode = mode
        self.config_data.scheduler_action = action
        self.config_data.scheduler_warn_before = warn_before
        self.config_data.scheduler_daily_repeat = daily_repeat

        if mode == "clock":
            try:
                hour = max(0, min(23, int(self._hour_combo.get())))
                minute = max(0, min(59, int(self._minute_combo.get())))
            except ValueError:
                messagebox.showerror("Hatalı Saat", "Lütfen geçerli bir saat ve dakika seçin.")
                return
            self.config_data.scheduler_hour = hour
            self.config_data.scheduler_minute = minute
            self.scheduler.schedule_clock(
                hour=hour,
                minute=minute,
                action=action,
                warn_before=warn_before,
                daily_repeat=daily_repeat,
            )
        else:
            try:
                hrs = max(0, int(self._cd_hours_entry.get().strip() or "0"))
                mins = max(0, int(self._cd_mins_entry.get().strip() or "0"))
            except ValueError:
                messagebox.showerror("Hatalı Süre", "Lütfen geçerli bir saat ve dakika değeri girin.")
                return
            total_sec = hrs * 3600 + mins * 60
            if total_sec < 10:
                messagebox.showwarning("Kısa Süre", "Lütfen en az 1 dakika (veya 10 sn) süre girin.")
                return
            self.config_data.scheduler_countdown_hours = hrs
            self.config_data.scheduler_countdown_minutes = mins
            self.scheduler.schedule_countdown(
                total_seconds=total_sec,
                action=action,
                warn_before=warn_before,
            )

        save_config(self.config_data)
        self._close_warning_dialog()
        self._sync_status_ui()

    def start_quick_shutdown(self, minutes: int) -> None:
        self.scheduler.schedule_countdown(
            total_seconds=minutes * 60,
            action="shutdown",
            warn_before=self.config_data.scheduler_warn_before,
        )
        self._close_warning_dialog()
        self._sync_status_ui()

    def cancel_scheduler(self) -> None:
        self.scheduler.cancel()
        cancel_system_shutdown()
        self._close_warning_dialog()
        self._sync_status_ui()

    def _snooze_scheduler(self, minutes: int) -> None:
        self.scheduler.snooze(minutes=minutes)
        self._close_warning_dialog()
        self._sync_status_ui()

    def _close_warning_dialog(self) -> None:
        if self._warning_dialog is not None:
            try:
                if self._warning_dialog.winfo_exists():
                    self._warning_dialog.destroy()
            except Exception:
                pass
            self._warning_dialog = None

    def _show_warning_dialog(self, task: ScheduledTask, rem_seconds: int) -> None:
        self._close_warning_dialog()
        if task.action == "blackout":
            return  # Karartma için uyarı penceresi göstermeye gerek yok
        self.show_main_window()
        self._warning_dialog = ShutdownWarningDialog(
            parent=self,
            action_label=ACTION_LABELS.get(task.action, task.action),
            remaining_seconds=rem_seconds,
            on_snooze=lambda: self._snooze_scheduler(15),
            on_cancel=self.cancel_scheduler,
            on_now=lambda t=task: self._execute_scheduled_task(t, cancel_first=True),
        )

    def _execute_scheduled_task(self, task: ScheduledTask, cancel_first: bool = False) -> None:
        if cancel_first:
            self.scheduler.cancel()
        self._close_warning_dialog()
        self._sync_status_ui()

        if task.action == "blackout":
            if not self.blackout.is_active:
                self.toggle_blackout()
        else:
            execute_power_action(task.action)

    # ------------------------------------------------------------------ PC Araçları & Ayarlar
    def toggle_keep_awake(self) -> None:
        self._set_keep_awake(not self._keep_awake_active, duration_hours=0)

    def _set_keep_awake(self, enabled: bool, duration_hours: int = 0) -> None:
        self._keep_awake_active = enabled
        set_keep_awake(enabled)
        if enabled and duration_hours > 0:
            self._keep_awake_until = datetime.now() + timedelta(hours=duration_hours)
        else:
            self._keep_awake_until = None
        self._sync_status_ui()

    def _toggle_audio_mute(self) -> None:
        new_state = self.audio.toggle_mute()
        if new_state is not None:
            self._refresh_system_metrics()

    def _confirm_and_run_power(self, action: str) -> None:
        label = ACTION_LABELS.get(action, action)
        if messagebox.askyesno("Onay", f"Bilgisayar şimdi '{label}' moduna geçirilsin mi?"):
            execute_power_action(action)

    def _toggle_autostart(self) -> None:
        enabled = self._autostart_var.get()
        try:
            set_autostart(enabled, build_autostart_command())
            self.config_data.autostart_windows = enabled
            save_config(self.config_data)
        except OSError as exc:
            messagebox.showerror("Kayıt Defteri Hatası", f"Başlangıç ayarı güncellenemedi: {exc}")
            self._autostart_var.set(is_autostart_enabled())

    def _save_general_settings(self) -> None:
        self.config_data.start_minimized = self._start_minimized_var.get()
        self.config_data.minimize_to_tray_on_close = self._minimize_on_close_var.get()
        self.config_data.keep_awake_default = self._keep_awake_default_var.get()
        save_config(self.config_data)

    def _reset_all_settings(self) -> None:
        if not messagebox.askyesno("Ayarları Sıfırla", "Tüm ayarlar varsayılana döndürülsün mü?"):
            return
        self.config_data = AppConfig()
        save_config(self.config_data)
        self._sync_hotkey_registrations()
        self._blackout_hk_badge.configure(text=self.config_data.blackout_hotkey.label)
        self._header_blackout_btn.configure(text=f"Ekranları Karart ({self.config_data.blackout_hotkey.label})")
        self._strict_lock_var.set(self.config_data.strict_lock)
        self._hide_cursor_var.set(self.config_data.hide_cursor)
        self._mute_on_blackout_var.set(self.config_data.mute_on_blackout)
        self._show_hint_var.set(self.config_data.show_unlock_hint)
        self._opacity_slider.set(self.config_data.blackout_opacity)
        self._opacity_label.configure(text=f"Karartma Seviyesi: %{int(self.config_data.blackout_opacity * 100)}")
        self._idle_blackout_var.set(self.config_data.idle_blackout_enabled)
        self._idle_power_var.set(self.config_data.idle_power_enabled)
        self._start_minimized_var.set(self.config_data.start_minimized)
        self._minimize_on_close_var.set(self.config_data.minimize_to_tray_on_close)
        self._keep_awake_default_var.set(self.config_data.keep_awake_default)
        self._sync_status_ui()

    # ------------------------------------------------------------------ Döngü ve Durum Güncelleme
    def _tick_loop(self) -> None:
        if self._exiting:
            return

        now = datetime.now()

        # Zamanlayıcı kontrolü
        if self.scheduler.is_active:
            event = self.scheduler.tick(
                now=now,
                on_warning=self._show_warning_dialog,
                on_execute=self._execute_scheduled_task,
            )
            if event is None and self._warning_dialog is not None and self._warning_dialog.winfo_exists():
                self._warning_dialog.update_remaining(self.scheduler.remaining_seconds(now=now))

        # Uyanık Tut süre bitimi
        if self._keep_awake_active and self._keep_awake_until is not None and now >= self._keep_awake_until:
            self._set_keep_awake(False)

        # Hareketsizlik (Idle) otomasyonu
        idle_sec = get_idle_seconds()
        if idle_sec < 10:
            self._idle_blackout_fired = False
            self._idle_power_fired = False

        if (
            self.config_data.idle_blackout_enabled
            and not self.blackout.is_active
            and not self._idle_blackout_fired
            and idle_sec >= self.config_data.idle_blackout_minutes * 60
        ):
            self._idle_blackout_fired = True
            self.toggle_blackout()

        if (
            self.config_data.idle_power_enabled
            and not self._idle_power_fired
            and idle_sec >= self.config_data.idle_power_minutes * 60
        ):
            self._idle_power_fired = True
            execute_power_action(self.config_data.idle_power_action)

        self._sync_status_ui()
        if int(now.timestamp()) % 2 == 0:
            self._refresh_system_metrics()

        self.after(1000, self._tick_loop)

    def _refresh_system_metrics(self) -> None:
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        uptime = format_duration(int(get_uptime_seconds()))
        idle = format_duration(int(get_idle_seconds()))
        muted = self.audio.get_mute()
        vol = self.audio.get_volume_scalar()
        vol_txt = f"%{int(round(vol * 100))}" if vol is not None else "—"
        mute_txt = "Sessizde" if muted else "Açık"

        if hasattr(self, "_mute_toggle_btn"):
            self._mute_toggle_btn.configure(
                text=f"Ses: {mute_txt} ({vol_txt})",
                fg_color="#B45309" if muted else "#334155",
            )

        self._sys_metrics_label.configure(
            text=(
                f"CPU Kullanımı: %{cpu:.1f}   |   Bellek (RAM): %{mem.percent:.1f} "
                f"({mem.used // (1024**3):.1f} / {mem.total // (1024**3):.1f} GB)\n"
                f"Sistem Açık Kalma Süresi: {uptime}   |   Son Girdi Boşta Süresi: {idle}   |   "
                f"Ana Ses: {mute_txt} ({vol_txt})"
            )
        )

    def _sync_status_ui(self) -> None:
        now = datetime.now()
        tray_timer = ""

        # Zamanlayıcı kartı
        if self.scheduler.is_active and self.scheduler.active_task is not None:
            task = self.scheduler.active_task
            rem = self.scheduler.remaining_seconds(now=now)
            rem_str = format_duration(rem)
            action_name = ACTION_LABELS.get(task.action, task.action)
            target_str = task.target_time.strftime("%d.%m.%Y %H:%M")

            self._timer_big_label.configure(text=f"{rem_str}  •  {action_name}", text_color="#FBBF24")
            repeat_txt = " (Her gün tekrarlı)" if task.daily_repeat else ""
            self._timer_detail_label.configure(
                text=f"Hedef Zaman: {target_str}{repeat_txt}",
                text_color="#CBD5E1",
            )
            self._snooze_btn.configure(state="normal")
            self._cancel_timer_btn.configure(state="normal")
            tray_timer = f"{action_name}: {rem_str}"
        else:
            self._timer_big_label.configure(text="Zamanlayıcı Pasif", text_color="#94A3B8")
            self._timer_detail_label.configure(
                text="Aşağıdan saat veya geri sayım seçip zamanlayıcıyı başlatabilirsiniz.",
                text_color="#64748B",
            )
            self._snooze_btn.configure(state="disabled")
            self._cancel_timer_btn.configure(state="disabled")

        # Uyanık Tut buton & etiketleri
        if self._keep_awake_active:
            if self._keep_awake_until is not None:
                rem_awake = format_duration(int((self._keep_awake_until - now).total_seconds()))
                awake_txt = f"Açık ({rem_awake})"
            else:
                awake_txt = "Açık (Süresiz)"
            self._header_awake_btn.configure(text=f"Uyanık Tut: Açık", fg_color="#059669")
            self._awake_status_label.configure(text=f"Durum: {awake_txt}", text_color="#34D399")
        else:
            self._header_awake_btn.configure(text="Uyanık Tut: Kapalı", fg_color="#1E293B")
            self._awake_status_label.configure(text="Durum: Kapalı", text_color="#94A3B8")

        # Alt durum çubuğu
        if self.blackout.is_active:
            left_status = f"Karartma Aktif • Açmak için: {self.config_data.blackout_hotkey.label}"
        elif tray_timer:
            left_status = f"Aktif Sayaç: {tray_timer}"
        else:
            left_status = f"Hazır • Karartma Tuşu: {self.config_data.blackout_hotkey.label}"

        idle_now = int(get_idle_seconds())
        self._status_left.configure(text=left_status)
        self._status_right.configure(
            text=f"Boşta: {format_duration(idle_now)}  |  Uyanık Tut: {'Açık' if self._keep_awake_active else 'Kapalı'}"
        )

        self.tray.update_state(
            blackout_active=self.blackout.is_active,
            keep_awake=self._keep_awake_active,
            hotkey_label=self.config_data.blackout_hotkey.label,
            timer_text=tray_timer,
        )

    # ------------------------------------------------------------------ Pencere & Çıkış
    def show_main_window(self) -> None:
        self.deiconify()
        self.state("normal")
        self.lift()
        self.focus_force()

    def _on_close_requested(self) -> None:
        if self.config_data.minimize_to_tray_on_close:
            self.withdraw()
        else:
            self.quit_app()

    def quit_app(self) -> None:
        self._exiting = True
        self.blackout.deactivate()
        self.hotkeys.set_strict_lock(False)
        self.hotkeys.stop()
        if self._keep_awake_active:
            set_keep_awake(False)
        self.tray.stop()
        self.destroy()
