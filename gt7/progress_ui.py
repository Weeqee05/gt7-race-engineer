"""Progress dashboard backed by the local session archive."""

from collections import defaultdict
from math import ceil
from threading import Event

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView

from .analysis import laptime
from .archive_ui import duration
from .home import stamp
from .progress import group_key, load_progress
from .settings import car_name
from .widgets import (
    ACCENT,
    MINT,
    MUTED,
    Metric,
    Page,
    card,
    cells,
    label,
    plot,
    row,
    table,
)


class Stats(Page):
    def __init__(self, app):
        super().__init__("Статистика")
        self.app = app
        self.races = Metric("Заезды", "Свои записи PS5")
        self.laps = Metric("Круги", "Полностью записаны")
        self.driven = Metric("Время", "Сумма длительностей")
        self.body.addLayout(row(self.races, self.laps, self.driven))
        box, lay = card("Результаты по трассам и автомобилям")
        self.groups = table(["Трасса", "Автомобиль", "Заезды", "Круги", "Рекорд"])
        self.groups.setMinimumHeight(105)
        self.groups.setMaximumHeight(145)
        self.groups.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        lay.addWidget(self.groups)
        self.body.addWidget(box)

        self.selection = label("Выберите трассу и автомобиль.", "h2", True)
        self.body.addWidget(self.selection)
        self.status = label("", "muted", True)
        self.body.addWidget(self.status)
        self.personal, lay = card("Лучшее время по тренировкам")
        self.chart = plot("Тренировка", "Время круга, с")
        legend = self.chart.addLegend(offset=(-8, 8))
        legend.anchor((1, 0), (1, 0), offset=(-8, 8))
        lay.addWidget(self.chart)
        self.compared, lay = card("Разница с закреплённым кругом")
        self.gaps = plot("Тренировка", "Разница, с")
        lay.addWidget(self.gaps)
        for chart in (self.chart, self.gaps):
            chart.setMinimumHeight(190)
            chart.setMaximumHeight(300)
        self.body.addLayout(row(self.personal, self.compared))
        self.runs = table(
            ["Тренировка", "Дата", "Заезд", "Лучший круг", "Личный рекорд", "К эталону"]
        )
        self.runs.setMinimumHeight(140)
        self.body.addWidget(self.runs)
        for widget in (self.personal, self.compared, self.runs):
            widget.hide()

        self.by_group = {}
        self.progress = None
        self.signature = None
        self.cancelled = Event()
        self.groups.itemSelectionChanged.connect(self.chart_group)

    def showEvent(self, event):
        super().showEvent(event)
        self.chart_group()

    def selected_key(self):
        item = self.groups.item(self.groups.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self, records):
        self.races.value.setText(str(len(records)))
        self.laps.value.setText(str(sum(s["laps"] for s in records)))
        self.driven.value.setText(duration(sum(s["duration"] for s in records)))
        key = self.selected_key()
        self.by_group = defaultdict(list)
        for session in records:
            self.by_group[group_key(session)].append(session)
        self.groups.blockSignals(True)
        self.groups.setRowCount(0)
        selected_row = 0
        for i, (group, sessions) in enumerate(self.by_group.items()):
            session = sessions[0]
            track = session["track"] or f"Без названия · заезд {session['id']}"
            best = min((s["best"] for s in sessions if s["best"]), default=None)
            cells(
                self.groups,
                i,
                [
                    track,
                    car_name(session["car"]),
                    len(sessions),
                    sum(s["laps"] for s in sessions),
                    laptime(best),
                ],
                group,
            )
            if group == key:
                selected_row = i
        if self.groups.rowCount():
            self.groups.selectRow(selected_row)
        self.groups.blockSignals(False)
        if self.isVisible():
            self.chart_group()

    def chart_group(self):
        key = self.selected_key()
        group = self.by_group.get(key)
        if not group:
            self.cancelled.set()
            self.signature = None
            self.selection.setText("Выберите трассу и автомобиль.")
            self.draw_progress(
                None, "История прогресса появится после первого завершённого заезда."
            )
            return

        selected = group[0]
        self.selection.setText(
            f"{selected['track'] or 'Без названия'} · {car_name(selected['car'])}"
        )
        closed = tuple(s["id"] for s in group if s["closed"] and s["best"])
        pinned = self.app.db.pinned_lap(selected["car"], selected["track"])
        fingerprint = (key, closed, pinned["id"] if pinned else None)
        if fingerprint == self.signature:
            return
        self.cancelled.set()
        self.cancelled = cancelled = Event()
        self.signature = fingerprint
        if not closed:
            self.draw_progress(
                None, "Для графика нужен хотя бы один полный круг завершённого заезда."
            )
            return

        self.draw_progress(None, "Подготовка истории прогресса…")

        def ready(progress):
            if not cancelled.is_set():
                self.draw_progress(progress)

        self.app.job(
            lambda db: load_progress(db, closed, pinned, cancelled),
            ready,
            lambda msg: self.draw_progress(None, msg) if not cancelled.is_set() else None,
        )

    def draw_progress(self, progress, status=""):
        self.progress = progress
        self.chart.clear()
        self.gaps.clear()
        self.runs.setRowCount(0)
        runs = progress.trainings if progress else ()
        has_deltas = any(run.delta_ms is not None for run in runs)
        self.personal.setVisible(bool(runs))
        self.compared.setVisible(has_deltas)
        self.runs.setVisible(bool(runs))
        if progress is None:
            self.status.setText(status)
            return
        numbers = [run.number for run in runs]
        if runs:
            self.chart.plot(
                numbers,
                [r.best_ms / 1000 for r in runs],
                pen=pg.mkPen(MUTED, width=1.2),
                symbol="o",
                symbolBrush=MUTED,
                name="Лучший в тренировке",
            )
            self.chart.plot(
                numbers,
                [r.record_ms / 1000 for r in runs],
                pen=pg.mkPen(MINT, width=2),
                symbol="o",
                symbolBrush=MINT,
                name="Личный рекорд",
            )
            step = max(1, ceil(len(runs) / 6))
            ticks = numbers[::step]
            if len(runs) - ticks[-1] >= step * 0.5:
                ticks.append(len(runs))
            for chart in (self.chart, self.gaps):
                chart.getAxis("bottom").setTicks([[(n, str(n)) for n in ticks]])
                chart.enableAutoRange(axis="y")
                chart.setXRange(0.6, len(runs) + 0.4, padding=0)
            # A flat baseline separates lost time from sessions that beat the reference.
            if has_deltas:
                self.gaps.addLine(y=0, pen=pg.mkPen(MUTED, style=Qt.PenStyle.DashLine))
                self.gaps.plot(
                    numbers,
                    [np.nan if r.delta_ms is None else r.delta_ms / 1000 for r in runs],
                    pen=pg.mkPen(ACCENT, width=1.8),
                    connect="finite",
                    symbol="o",
                    symbolBrush=[MINT if (r.delta_ms or 0) < 0 else ACCENT for r in runs],
                )
        for i, r in enumerate(runs):
            gap = f"{r.delta_ms / 1000:+.3f} с" if r.delta_ms is not None else "—"
            cells(
                self.runs,
                i,
                [r.number, stamp(r.started), r.sid, laptime(r.best_ms), laptime(r.record_ms), gap],
            )
            if r.reason:
                self.runs.item(i, 5).setToolTip(r.reason)

        if progress.error:
            status = f"Эталон недоступен. {progress.error}"
        elif progress.reference_ms is None:
            status = "Закрепите круг в истории, чтобы увидеть разницу на каждой тренировке."
        else:
            unavailable = sum(r.delta_ms is None for r in runs)
            status = (
                f"Текущий эталон · {progress.reference_caption} · {laptime(progress.reference_ms)}"
            )
            if unavailable:
                status += f" · Без сопоставления: {unavailable}"
        self.status.setText(status)
