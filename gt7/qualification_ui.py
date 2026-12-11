"""Sport Mode event selection and the local weekly qualifying result."""

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QInputDialog, QLineEdit

from .analysis import laptime
from .home import stamp
from .leaderboard import parse_result
from .qualification import current_week, weekly_result
from .settings import car_name
from .widgets import Metric, Page, button, card, cells, label, row, table


class QualificationPage(Page):
    def __init__(self, app):
        super().__init__("Квалификация Sport")
        self.app = app
        self.key = None
        self.start = button("Начать запись", self.start_recording, "primary")
        self.head.addWidget(self.start)

        setup, lay = card("Еженедельная гонка")
        self.slot = QComboBox()
        self.slot.addItems(["A", "B", "C"])
        monday = current_week()
        self.week = QDateEdit(QDate(monday.year, monday.month, monday.day))
        self.week.setDisplayFormat("dd.MM.yyyy")
        self.week.setCalendarPopup(True)
        self.week.setMinimumDate(QDate(2022, 3, 4))
        self.track = QLineEdit(app.cfg.values["track"])
        self.track.setMaxLength(100)
        self.track.setPlaceholderText("Трасса и конфигурация из меню GT7")
        self.rename = button("Исправить название", self.rename_track, "quiet")
        lay.addLayout(
            row(label("Гонка"), self.slot, label("Начало недели события"), self.week, None)
        )
        lay.addLayout(row(label("Трасса"), self.track, self.rename))
        lay.addWidget(
            label(
                "Выберите гонку A, B или C и дату начала её текущей ротации. В GT7 запустите «Квалификационный заезд».",
                "muted",
                True,
            )
        )
        self.body.addWidget(setup)

        self.best = Metric("Лучшее время недели", "Пока нет результата")
        self.count = Metric("Попытки записи", "Заезды по выбранному событию")
        self.body.addLayout(row(self.best, self.count))

        manual, lay = card("Время из таблицы GT7")
        self.official = QLineEdit()
        self.official.setPlaceholderText("Например, 1:32.456")
        self.save = button("Сохранить время", self.save_time, "quiet")
        lay.addLayout(row(self.official, self.save))
        lay.addWidget(
            label(
                "Если время уже стоит в GT7 до первой записи, внесите его вручную. Пустое поле удаляет только ручной результат.",
                "muted",
                True,
            )
        )
        self.body.addWidget(manual)

        self.runs = table(["Дата", "Автомобиль", "Полные круги", "Лучший подтверждённый"])
        self.runs.setMinimumHeight(150)
        self.body.addWidget(self.runs)
        self.status = label("", "accent", True)
        self.body.addWidget(self.status)
        self.body.addStretch()
        self.slot.currentIndexChanged.connect(self.select_event)
        self.week.dateChanged.connect(self.select_event)

    def event_key(self):
        return self.week.date().toString("yyyy-MM-dd"), self.slot.currentText()

    def open_event(self):
        return self.app.db.open_qualifying_event(*self.event_key(), self.track.text())

    def select_event(self):
        self.status.clear()
        self.refresh()

    def refresh(self):
        key = self.event_key()
        event = self.app.db.qualifying_event(*key)
        if self.key != key:
            self.key = key
            self.track.setText(event["track"] if event else self.app.cfg.values["track"])
            self.official.setText(
                laptime(event["manual_ms"]) if event and event["manual_ms"] else ""
            )
        self.track.setReadOnly(event is not None)
        self.rename.setVisible(event is not None)
        result = weekly_result(self.app.db, event)
        self.best.value.setText(laptime(result.ms))
        self.best.detail.setText(
            "Сохранено по телеметрии GT7"
            if result.recorded
            else "Внесено вручную из таблицы GT7"
            if result.ms is not None
            else "Пока нет результата"
        )
        runs = self.app.db.qualifying_runs(event["id"]) if event else []
        self.count.value.setText(str(len(runs)))
        self.runs.setRowCount(0)
        for i, session in enumerate(runs):
            cells(
                self.runs,
                i,
                [
                    stamp(session["started"]),
                    car_name(session["car"]),
                    session["laps"],
                    laptime(session["best"]),
                ],
                session["id"],
            )

    def rename_track(self):
        if self.app.rt.state()[0].mode == "qualifying":
            self.status.setText("Остановите запись квалификации перед изменением трассы.")
            return
        event = self.app.db.qualifying_event(*self.event_key())
        if not event:
            return
        track, ok = QInputDialog.getText(
            self,
            "Трасса недельного события",
            "Укажите правильное название и конфигурацию для всех записей события.",
            text=event["track"],
        )
        if not ok:
            return
        try:
            self.app.db.rename_qualifying_track(event["id"], track)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.track.setText(track.strip()[:100])
        self.status.setText("Название трассы обновлено во всех попытках события.")
        self.app.refresh()

    def save_time(self):
        if self.app.rt.state()[0].mode == "qualifying":
            self.status.setText("Остановите запись квалификации, чтобы изменить ручное время.")
            return
        try:
            value = self.official.text().strip()
            ms = parse_result(value) if value else None
            if ms is None and not self.app.db.qualifying_event(*self.event_key()):
                return
            event = self.open_event()
            self.app.db.set_qualifying_time(event["id"], ms)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.key = None
        self.status.setText("Ручное время сохранено." if ms is not None else "Ручное время снято.")
        self.refresh()

    def start_recording(self):
        if self.app.rt.state()[0].mode != "idle":
            self.status.setText("Остановите текущую запись или воспроизведение.")
            return
        try:
            event = self.open_event()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.refresh()
        self.app.capture("qualifying", event=event)
        self.app.notice(f"Гонка {event['slot']} · Откройте квалификационный заезд в GT7.")
