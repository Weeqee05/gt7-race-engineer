from collections import defaultdict
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
)

from .analysis import laptime
from .compare_ui import session_title
from .home import stamp
from .local_voice import local_comment
from .settings import CATEGORIES, car_name
from .widgets import MINT, Metric, Page, button, card, cells, label, plot, row, table


def duration(sec):
    seconds = int(max(0, sec))
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def fill_sessions(combo, records):
    current = combo.currentData()
    combo.blockSignals(True)
    combo.clear()
    for s in records:
        combo.addItem(session_title(s), s["id"])
    i = combo.findData(current)
    if i >= 0:
        combo.setCurrentIndex(i)
    combo.blockSignals(False)


class History(Page):
    def __init__(self, app):
        super().__init__("История гонок")
        self.app = app
        self.records = []
        self.head.addWidget(button("Записать повтор PS5", app.record_leaderboard, "primary"))
        self.head.addWidget(button("Импорт эталона", self.import_reference, "quiet"))
        self.head.addWidget(button("Копия базы", self.backup, "quiet"))
        self.find = QLineEdit()
        self.find.setPlaceholderText("Поиск по трассе, автомобилю, дате или номеру…")
        self.find.setClearButtonEnabled(True)
        self.mode = QComboBox()
        self.mode.addItems(["Все записи", "Мои заезды", "Эталоны"])
        self.body.addLayout(row(self.find, self.mode))
        self.rows = table(
            [
                "Заезд",
                "Дата и время",
                "Режим",
                "Трасса",
                "Автомобиль",
                "Круги",
                "Лучший",
                "Длительность",
            ]
        )
        self.rows.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.rows.setSortingEnabled(True)
        self.rows.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.rows.setMinimumHeight(210)
        self.body.addWidget(self.rows)
        self.hint = label("", "muted", True)
        self.body.addWidget(self.hint)
        self.body.addLayout(
            row(
                button("Воспроизвести", self.replay, "primary"),
                button("Сравнить круги", self.compare),
                button("Отчёт инженера", self.report),
                None,
            )
        )
        self.body.addLayout(
            row(
                button("Экспорт CSV", lambda: self.export("csv"), "quiet"),
                button("Экспорт JSON", lambda: self.export("json"), "quiet"),
                button("Название трассы", self.rename, "quiet"),
                None,
                button("Удалить", self.remove, "quiet"),
            )
        )
        self.body.addStretch()
        self.find.textChanged.connect(self.draw)
        self.mode.currentIndexChanged.connect(self.draw)
        self.rows.itemSelectionChanged.connect(self.description)
        self.rows.cellDoubleClicked.connect(lambda *_: self.replay())

    def refresh(self, records):
        self.records = records
        self.draw()

    def ids(self):
        return [
            self.rows.item(i.row(), 0).data(Qt.ItemDataRole.UserRole)
            for i in self.rows.selectionModel().selectedRows()
        ]

    def draw(self):
        selected = set(self.ids())
        self.rows.blockSignals(True)
        self.rows.setSortingEnabled(False)
        self.rows.setRowCount(0)
        query = self.find.text().strip().casefold()
        mode = (None, "live", "reference")[self.mode.currentIndex()]
        for s in self.records:
            if mode and s["mode"] != mode:
                continue
            vals = [
                s["id"],
                stamp(s["started"]),
                s["reason"] if s["mode"] == "reference" else "PS5",
                s["track"] or "Без названия",
                car_name(s["car"]),
                s["laps"],
                laptime(s["best"]),
                duration(s["duration"]),
            ]
            if query and query not in " ".join(map(str, vals)).casefold():
                continue
            r = self.rows.rowCount()
            cells(
                self.rows,
                r,
                vals,
                s["id"],
                [s["id"], s["started"], None, None, None, s["laps"], s["best"] or 0, s["duration"]],
            )
        self.rows.setSortingEnabled(True)
        for r in range(self.rows.rowCount()):
            if self.rows.item(r, 0).data(Qt.ItemDataRole.UserRole) in selected:
                for c in range(self.rows.columnCount()):
                    self.rows.item(r, c).setSelected(True)
        if self.rows.rowCount() and not self.ids():
            self.rows.selectRow(0)
        self.rows.blockSignals(False)
        self.description()

    def description(self):
        ids = self.ids()
        if len(ids) == 1:
            s = self.app.db.session(ids[0])
            if s:
                burn = f"{s['burn']:.2f} л/круг" if s["burn"] else "—"
                self.hint.setText(
                    f"Средний темп {laptime(s['average'])}   ·   Расход {burn}   ·   "
                    f"{s['reason'] or 'Идёт запись'}"
                )
        else:
            self.hint.setText(
                "Выделите заезды с Ctrl или Shift для сравнения."
                if self.rows.rowCount()
                else "Нет заездов по этому фильтру."
                if self.records
                else "Здесь будут ваши заезды PS5 и импортированные эталоны."
            )

    def one(self):
        ids = self.ids()
        if len(ids) != 1:
            self.hint.setText("Выберите один заезд.")
            return None
        return self.app.db.session(ids[0])

    def compare(self):
        ids = self.ids()
        if ids:
            self.app.go(2)
            comp = self.app.compare_page
            comp.clear_result()
            comp.session.blockSignals(True)
            comp.session.setCurrentIndex(comp.session.findData(ids[0]) if len(ids) == 1 else 0)
            comp.session.blockSignals(False)
            comp.set_sessions(ids)
            comp.calculate()
        else:
            self.hint.setText("Выберите заезды для сравнения.")

    def replay(self):
        s = self.one()
        if s:
            self.app.play(s)

    def report(self):
        s = self.one()
        if s:
            self.app.go(5)
            combo = self.app.engineer.session
            combo.setCurrentIndex(combo.findData(s["id"]))

    def import_reference(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт эталона", "", "Телеметрия (*.json)")
        if not path:
            return
        driver, ok = QInputDialog.getText(self, "Импорт эталона", "Имя гонщика (необязательно)")
        if ok:
            self.load_reference(path, driver)

    def load_reference(self, path, driver):
        def imported(sid):
            self.mode.setCurrentIndex(0)
            self.find.clear()
            self.app.refresh()
            for row_index in range(self.rows.rowCount()):
                if self.rows.item(row_index, 0).data(Qt.ItemDataRole.UserRole) == sid:
                    self.rows.selectRow(row_index)
                    self.rows.scrollToItem(self.rows.item(row_index, 0))
                    break
            self.app.notice("Эталон загружен. Выделите его и свой заезд с Ctrl для сравнения.")

        self.app.notice("Чтение файла телеметрии…")
        self.app.job(lambda db: db.import_reference(path, driver), imported)

    def backup(self):
        file, _ = QFileDialog.getSaveFileName(
            self, "Резервная копия", "gt7-backup.sqlite3", "База SQLite (*.sqlite3)"
        )
        if file:
            self.app.job(
                lambda db: db.backup(file), lambda _: self.app.notice("Резервная копия сохранена")
            )

    def export(self, ext):
        s = self.one()
        if not s:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт телеметрии", f"gt7-{s['id']}.{ext}", f"Файл {ext.upper()} (*.{ext})"
        )
        if path:
            dest = str(Path(path).with_suffix("." + ext))
            self.app.job(
                lambda db: db.export(s["id"], dest),
                lambda _: self.app.notice("Телеметрия экспортирована"),
            )

    def rename(self):
        s = self.one()
        if s:
            name, ok = QInputDialog.getText(
                self, "Название трассы", "Название для этого заезда", text=s["track"]
            )
            if ok:
                self.app.db.rename_track(s["id"], name[:100])
                self.app.compare_page.clear_result()
                self.app.refresh()

    def remove(self):
        ids = self.ids()
        if not ids:
            return
        v, _ = self.app.rt.state()
        if (
            v.mode == "replay"
            and v.sid in ids
            or any(not self.app.db.session(i)["closed"] for i in ids)
        ):
            self.app.notice("Остановите запись или повтор выбранного заезда.")
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Удаление заездов")
        dialog.setText(f"Удалить выбранные заезды ({len(ids)}) вместе с телеметрией?")
        confirm = dialog.addButton("Удалить", QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton() == confirm:
            for sid in ids:
                self.app.db.delete(sid)
            self.app.refresh()


class CoachPage(Page):
    def __init__(self, app):
        super().__init__("Гоночный инженер")
        self.app = app
        self.request_id = 0
        self.session = QComboBox()
        self.body.addLayout(row(label("Заезд"), self.session))
        box, lay = card("Разбор пилотирования")
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(135)
        lay.addWidget(self.report)
        self.body.addWidget(box)
        box, lay = card("Бортовой журнал")
        self.notes = table(["Время", "Категория", "Сообщение"])
        self.notes.setMinimumHeight(135)
        lay.addWidget(self.notes)
        self.body.addWidget(box)
        self.local = label("", "muted", True)
        self.ai = button("Пояснить отчёт через Ollama", self.explain, "quiet")
        self.body.addLayout(
            row(self.ai, button("Настройки голоса", lambda: app.go(8), "quiet"), None)
        )
        self.body.addWidget(self.local)
        self.session.currentIndexChanged.connect(self.draw)

    def refresh(self, sessions):
        fill_sessions(self.session, sessions)
        self.draw()

    def draw(self):
        sid = self.session.currentData()
        if getattr(self, "current_sid", None) != sid:
            self.request_id += 1
            self.local.clear()
        self.current_sid = sid
        s = self.app.db.session(sid) if sid else None
        self.report.setPlainText(
            (
                s["report"]
                or (
                    "Идёт запись. Разбор будет готов после заезда."
                    if not s["closed"]
                    else "Для отчёта недостаточно данных."
                )
            )
            if s
            else "Запишите заезд, чтобы получить разбор кругов."
        )
        self.notes.setRowCount(0)
        if s:
            for n in self.app.db.notes(sid):
                cells(
                    self.notes,
                    self.notes.rowCount(),
                    [duration(n["t"]), CATEGORIES.get(n["category"], "Данные"), n["text"]],
                )
            self.notes.resizeRowsToContents()
        self.ai.setEnabled(bool(s and s["report"] and self.app.cfg.values["model"]))
        self.ai.setToolTip("Имя локальной модели задаётся в настройках")

    def explain(self):
        s = self.app.db.session(self.session.currentData())
        if not s:
            return
        token = self.request_id = self.request_id + 1
        self.local.setText("Локальная модель читает отчёт…")
        model = self.app.cfg.values["model"]

        def show(text):
            if token == self.request_id:
                self.local.setText(text)

        self.app.job(
            lambda _: local_comment(model, s["report"]),
            lambda answer: show("Комментарий Ollama\n" + answer),
            lambda err: show("Ollama недоступна. " + err),
        )


class Stats(Page):
    def __init__(self):
        super().__init__("Статистика")
        self.races = Metric("Заезды", "Все записи режима")
        self.laps = Metric("Круги", "Полностью записаны")
        self.driven = Metric("Время", "Сумма длительностей")
        self.body.addLayout(row(self.races, self.laps, self.driven))
        box, lay = card("Результаты по трассам и автомобилям")
        self.groups = table(["Трасса", "Автомобиль", "Заезды", "Круги", "Рекорд"])
        self.groups.setMinimumHeight(120)
        self.groups.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        lay.addWidget(self.groups)
        self.body.addWidget(box)
        box, lay = card("Динамика лучшего круга")
        self.chart = plot("Номер заезда", "Время, с")
        lay.addWidget(self.chart)
        self.body.addWidget(box)
        self.records = []
        self.by_group = {}
        self.groups.itemSelectionChanged.connect(self.chart_group)

    def refresh(self, records):
        self.records = records
        self.draw()

    def draw(self):
        selected = self.records
        self.races.value.setText(str(len(selected)))
        self.laps.value.setText(str(sum(s["laps"] for s in selected)))
        self.driven.value.setText(duration(sum(s["duration"] for s in selected)))
        self.by_group = defaultdict(list)
        for s in selected:
            key = (s["track"] or f"Без названия · заезд {s['id']}", s["car"])
            self.by_group[key].append(s)
        self.groups.blockSignals(True)
        self.groups.setRowCount(0)
        for i, ((track, car), runs) in enumerate(self.by_group.items()):
            best = min((s["best"] for s in runs if s["best"]), default=None)
            cells(
                self.groups,
                i,
                [track, car_name(car), len(runs), sum(s["laps"] for s in runs), laptime(best)],
            )
        if self.groups.rowCount():
            self.groups.selectRow(0)
        self.groups.blockSignals(False)
        self.chart_group()

    def chart_group(self):
        self.chart.clear()
        i = self.groups.currentRow()
        if 0 <= i < len(self.by_group):
            runs = sorted(
                (s for s in list(self.by_group.values())[i] if s["best"]), key=lambda s: s["id"]
            )
            if runs:
                self.chart.plot(
                    [s["id"] for s in runs],
                    [s["best"] / 1000 for s in runs],
                    pen=pg.mkPen(MINT, width=2),
                    symbol="o",
                    symbolBrush=MINT,
                )
