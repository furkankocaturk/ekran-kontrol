"""Zamanlayıcı ve otomatik kapatma mantığı."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional


ACTION_LABELS: dict[str, str] = {
    "shutdown": "Bilgisayarı Kapat",
    "restart": "Yeniden Başlat",
    "sleep": "Uyku Modu",
    "hibernate": "Hazırda Beklet",
    "lock": "Bilgisayarı Kilitle",
    "blackout": "Ekranları Karart",
}


def compute_next_clock_target(hour: int, minute: int, now: Optional[datetime] = None) -> datetime:
    """Verilen saat/dakika için bir sonraki hedef zamanı hesaplar (geçtiyse yarına alır)."""
    current = now or datetime.now()
    target = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= current:
        target += timedelta(days=1)
    return target


def format_duration(seconds: int) -> str:
    """Saniye cinsinden süreyi okunaklı Türkçe metne çevirir."""
    secs = max(0, int(seconds))
    hours, rem = divmod(secs, 3600)
    minutes, sec = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{sec:02d}"
    return f"{minutes:02d}:{sec:02d}"


@dataclass
class ScheduledTask:
    """Aktif zamanlanmış görev bilgisi."""

    mode: str  # "clock" | "countdown"
    action: str  # shutdown | restart | sleep | hibernate | lock | blackout
    target_time: datetime
    warn_before: bool = True
    daily_repeat: bool = False
    clock_hour: int = 0
    clock_minute: int = 0
    warning_shown: bool = False


class PowerScheduler:
    """Otomatik kapatma ve zamanlanmış güç eylemlerini yöneten sınıf."""

    WARNING_LEAD_SECONDS = 60

    def __init__(self) -> None:
        self._task: Optional[ScheduledTask] = None

    @property
    def is_active(self) -> bool:
        return self._task is not None

    @property
    def active_task(self) -> Optional[ScheduledTask]:
        return self._task

    def schedule_clock(
        self,
        hour: int,
        minute: int,
        action: str,
        warn_before: bool = True,
        daily_repeat: bool = False,
        now: Optional[datetime] = None,
    ) -> ScheduledTask:
        target = compute_next_clock_target(hour, minute, now=now)
        self._task = ScheduledTask(
            mode="clock",
            action=action,
            target_time=target,
            warn_before=warn_before,
            daily_repeat=daily_repeat,
            clock_hour=hour,
            clock_minute=minute,
        )
        return self._task

    def schedule_countdown(
        self,
        total_seconds: int,
        action: str,
        warn_before: bool = True,
        now: Optional[datetime] = None,
    ) -> ScheduledTask:
        current = now or datetime.now()
        safe_seconds = max(5, int(total_seconds))
        self._task = ScheduledTask(
            mode="countdown",
            action=action,
            target_time=current + timedelta(seconds=safe_seconds),
            warn_before=warn_before,
            daily_repeat=False,
        )
        return self._task

    def snooze(self, minutes: int = 15, now: Optional[datetime] = None) -> Optional[ScheduledTask]:
        """Aktif görevi belirtilen dakika kadar erteler."""
        if self._task is None:
            return None
        current = now or datetime.now()
        base = max(current, self._task.target_time)
        self._task.target_time = base + timedelta(minutes=max(1, minutes))
        self._task.warning_shown = False
        return self._task

    def cancel(self) -> None:
        self._task = None

    def remaining_seconds(self, now: Optional[datetime] = None) -> int:
        if self._task is None:
            return 0
        current = now or datetime.now()
        diff = (self._task.target_time - current).total_seconds()
        return max(0, int(diff + 0.999)) if diff > 0 else 0

    def tick(
        self,
        now: Optional[datetime] = None,
        on_warning: Optional[Callable[[ScheduledTask, int], None]] = None,
        on_execute: Optional[Callable[[ScheduledTask], None]] = None,
    ) -> Optional[str]:
        """Her saniye çağrılır; uyarı veya yürütme durumunu döner ('warning' | 'executed' | None)."""
        if self._task is None:
            return None

        current = now or datetime.now()
        rem = (self._task.target_time - current).total_seconds()

        if rem <= 0:
            executed_task = self._task
            if executed_task.mode == "clock" and executed_task.daily_repeat:
                # Ertesi gün için yeniden planla (eğer action PC'yi kapatmıyorsa veya yeniden açılınca)
                next_target = compute_next_clock_target(
                    executed_task.clock_hour,
                    executed_task.clock_minute,
                    now=current + timedelta(seconds=2),
                )
                self._task = ScheduledTask(
                    mode="clock",
                    action=executed_task.action,
                    target_time=next_target,
                    warn_before=executed_task.warn_before,
                    daily_repeat=True,
                    clock_hour=executed_task.clock_hour,
                    clock_minute=executed_task.clock_minute,
                )
            else:
                self._task = None

            if on_execute is not None:
                on_execute(executed_task)
            return "executed"

        if (
            self._task.warn_before
            and not self._task.warning_shown
            and rem <= self.WARNING_LEAD_SECONDS
        ):
            self._task.warning_shown = True
            if on_warning is not None:
                on_warning(self._task, int(rem))
            return "warning"

        return None
