import time

from PySide6.QtWidgets import QVBoxLayout, QWidget

from .analysis import laptime
from .overview import Overview, compatible_reference, load_overview
from .settings import car_name
from .widgets import ACCENT, MINT, CircuitArt, Page, button, card, label, row


def stamp(epoch):
    return time.strftime("%d.%m.%Y  %H:%M", time.localtime(epoch))


class Home(Page):
    def __init__(self, app):
        super().__init__("Обзор заезда")
        self.app = app
        self.record = None
        self.summary_key = None
        self.overview = Overview()
        self.connect = button("Подключить PS5", app.connect_ps5, "primary")
        self.record_replay = button("Записать повтор PS5", app.record_leaderboard, "quiet")
        self.head.addWidget(button("Квалификация", app.open_qualification, "quiet"))
        self.head.addWidget(self.record_replay)
        self.head.addWidget(self.connect)

        self.connection, lay = card()
        self.connection.setObjectName("connectionCard")
        lay.setContentsMargins(21, 17, 21, 17)
        self.connection_status = label("PS5 отключена", "h2")
        self.connection_hint = label(
            "Подключите ПК и PS5 к одной сети. Приложение найдёт консоль или примет её IP из настроек.",
            "muted",
            True,
        )
        self.network_settings = button("Настройки сети", lambda: app.go(8), "quiet")
        text = QVBoxLayout()
        text.setSpacing(5)
        text.addWidget(self.connection_status)
        text.addWidget(self.connection_hint)
        lay.addLayout(row(text, None, self.network_settings))
        self.body.addWidget(self.connection)

        self.results = QWidget()
        columns = row()
        columns.setSpacing(13)
        columns.setContentsMargins(0, 0, 0, 0)
        self.results.setLayout(columns)
        left = QVBoxLayout()
        left.setSpacing(13)
        result, lay = card()
        lay.setContentsMargins(20, 17, 20, 17)
        lay.setSpacing(7)
        self.context = label("", "caption")
        self.track = label("", "trackTitle", True)
        self.car = label("", "muted", True)
        lay.addWidget(self.context)
        lay.addWidget(self.track)
        lay.addWidget(self.car)
        lay.addSpacing(2)
        self.time_label = label("Лучший круг заезда", "muted")
        self.best = label("—", "lapTime")
        self.delta = label("", "lapDelta")
        self.delta_caption = label("", "small", True)
        lay.addWidget(self.time_label)
        lay.addWidget(self.best)
        lay.addLayout(row(self.delta, self.delta_caption, None))
        self.details = label("", "muted", True)
        lay.addWidget(self.details)
        self.history_button = button("История гонок", lambda: app.go(6), "quiet")
        lay.addLayout(row(self.history_button, None))
        left.addWidget(result)

        self.coach, lay = card("Гоночный инженер")
        self.loss = label("", "accent", True)
        self.advice = label("", "muted", True)
        self.analyse = button("Разобрать участок", self.open_section, "quiet")
        lay.addWidget(self.loss)
        lay.addWidget(self.advice)
        lay.addLayout(row(self.analyse, None))
        left.addWidget(self.coach)
        left.addStretch()
        columns.addLayout(left, 5)

        self.chart, lay = card()
        self.map_title = label("Карта трассы", "h2")
        self.map_note = label("", "small")
        lay.addLayout(row(self.map_title, None, self.map_note))
        self.art = CircuitArt()
        lay.addWidget(self.art, 1)
        columns.addWidget(self.chart, 6)
        self.body.addWidget(self.results)
        self.body.addStretch()

    def refresh(self, sessions):
        self.record = next((s for s in sessions if s["mode"] == "live" and s["closed"]), None)
        record = self.record
        references = (
            []
            if record is None
            else [
                s for s in sessions if s["mode"] == "reference" and compatible_reference(record, s)
            ]
        )
        pinned = self.app.db.pinned_lap(record["car"], record["track"]) if record else None
        # Changes to an open recording need not reload the same completed session.
        key = (
            (
                record["id"],
                record["track"],
                pinned["id"] if pinned else None,
                tuple((s["id"], s["track"]) for s in references),
            )
            if record
            else None
        )
        if key == self.summary_key:
            return
        self.summary_key = key
        self.overview = Overview()
        if record:
            sid = record["id"]
            refs = [s["id"] for s in references]

            def ready(result):
                if self.summary_key == key:
                    self.overview = result
                    self.draw_current()

            self.app.job(lambda db: load_overview(db, sid, refs), ready)
        self.draw_current()

    def draw_current(self):
        state, diag = self.app.rt.state()
        trail, _ = self.app.rt.charts()
        self.render(state, diag, trail)

    def render(self, v, d, trail):
        recording = v.mode in ("live", "qualifying", "leaderboard")
        frame = v.frame if recording or v.mode == "replay" else None
        record = self.record
        self.record_replay.setEnabled(v.mode == "idle")
        self.connect.setEnabled(v.mode == "idle")
        show_result = record is not None or frame is not None
        self.results.setVisible(show_result)
        self.connection.setVisible(not show_result or (recording and frame is None))
        if self.connection.isVisibleTo(self):
            self.connection_status.setText(v.status if recording else "PS5 отключена")
        if not show_result:
            return

        overview = self.overview
        self.coach.setVisible(frame is None and record["best"] is not None)
        self.history_button.setVisible(record is not None and frame is None)
        self.delta.setVisible(False)
        self.delta_caption.setVisible(False)
        self.time_label.setVisible(True)
        self.best.setVisible(True)
        if frame is not None:
            self.context.setText(
                {
                    "live": "ТЕКУЩИЙ ЗАЕЗД",
                    "leaderboard": "ЗАПИСЬ ЭТАЛОНА",
                    "qualifying": "КВАЛИФИКАЦИЯ SPORT",
                    "replay": "ВОСПРОИЗВЕДЕНИЕ",
                }.get(v.mode, "ТЕЛЕМЕТРИЯ")
            )
            self.track.setText(v.track or "Трасса без названия")
            self.car.setText(car_name(frame.car))
            self.time_label.setText("Лучший круг по телеметрии")
            self.best.setText(laptime(frame.best_ms))
            self.details.setText(f"Круг {frame.lap}  ·  {v.status}")
            self.show_map(
                [(p[0], p[1]) for p in trail], (frame.x, frame.z), caption="Положение машины"
            )
            return

        self.context.setText("ПОСЛЕДНИЙ ЗАЕЗД  ·  " + stamp(record["started"]))
        self.track.setText(record["track"] or "Трасса без названия")
        self.car.setText(car_name(record["car"]))
        self.time_label.setText("Лучший круг заезда")
        self.best.setText(laptime(record["best"]))
        self.time_label.setVisible(record["best"] is not None)
        self.best.setVisible(record["best"] is not None)
        self.details.setText(
            lap_count(record["laps"]) if record["laps"] else "Заезд без полного круга"
        )
        comparison = overview.comparison
        external = comparison is not None and comparison.ref.mode == "reference"
        has_baseline = overview.has_pin or external
        self.delta_caption.setVisible(has_baseline)
        if has_baseline:
            if comparison is None or overview.baseline_error:
                self.delta_caption.setText(
                    overview.baseline_error or "Этот круг закреплён как эталон"
                )
            else:
                gap = comparison.laps[1].seconds - comparison.ref.seconds
                self.delta.setText(f"{gap:+.3f} с")
                self.delta.setStyleSheet(f"color: {ACCENT if gap > 0 else MINT};")
                name = "к закреплённому" if overview.has_pin else "к эталону"
                self.delta_caption.setText(f"{name} {laptime(comparison.ref.seconds * 1000)}")
                self.delta.show()

        if overview.section is not None:
            section = comparison.regions[overview.section]
            caption = "Участок с наибольшей потерей"
            own = (
                "К кругу эталона"
                if has_baseline
                else f"Круг {comparison.laps[1].number} к своему лучшему"
            )
            self.loss.setText(f"{section.title}  ·  +{overview.loss:.2f} с")
            self.advice.setText(f"{own}. {overview.advice}")
            self.loss.show()
            self.analyse.show()
        else:
            caption = (
                "Линия лучшего круга" if record["best"] is not None else "Записанная траектория"
            )
            message = (
                "На сопоставленных участках нет потерь от 0,05 с."
                if comparison is not None
                else "Запишите ещё один полный круг или загрузите эталон, чтобы найти потери по участкам."
            )
            self.advice.setText(message)
            self.loss.hide()
            self.analyse.hide()
        self.show_map(overview.path, highlight=overview.highlight, caption=caption)

    def show_map(self, points, marker=None, highlight=None, caption=""):
        self.chart.setVisible(points is not None and len(points) > 1)
        self.art.set_path(points, marker, highlight)
        self.map_note.setText(caption)

    def open_section(self):
        if self.overview.section is not None:
            self.app.compare_page.open_section(self.overview.comparison, self.overview.section)


def lap_count(count):
    tail = count % 10
    noun = (
        "кругов"
        if 11 <= count % 100 <= 14
        else "круг"
        if tail == 1
        else "круга"
        if 2 <= tail <= 4
        else "кругов"
    )
    return f"{count} {noun} в заезде"
