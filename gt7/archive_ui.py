from collections import defaultdict
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

from .analysis import laptime
from .compare_ui import session_title
from .home import stamp
from .local_voice import local_comment
from .references import reference_comparison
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
        self.pin_action = button("Закрепить круг", self.pin, "quiet")
        self.unpin_action = button("Снять закрепление", self.unpin, "quiet")
        self.compare_pin_action = button("Сравнить с закреплённым", self.compare_pinned)
        self.lap_log_action = button("Круги и статус записи", self.lap_log, "quiet")
        self.body.addLayout(
            row(
                self.pin_action,
                self.unpin_action,
                self.compare_pin_action,
                None,
                self.lap_log_action,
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
        s = self.app.db.session(ids[0]) if len(ids) == 1 else None
        pinned = self.app.db.pinned_lap(s["car"], s["track"]) if s else None
        self.pin_action.setEnabled(bool(s and s["closed"] and s["best"]))
        is_pinned = bool(pinned and pinned["sid"] == s["id"])
        self.unpin_action.setEnabled(is_pinned)
        self.compare_pin_action.setEnabled(bool(pinned and s["mode"] == "live" and s["best"]))
        self.lap_log_action.setEnabled(s is not None)
        if s:
            burn = f"{s['burn']:.2f} л/круг" if s["burn"] else "—"
            details = [
                f"Средний темп {laptime(s['average'])}",
                f"Расход {burn}",
                s["reason"] or "Идёт запись",
            ]
            if is_pinned:
                details.append(f"Круг {pinned['number']} закреплён · {laptime(pinned['ms'])}")
            elif pinned:
                details.append(f"Эталон · заезд {pinned['sid']}, круг {pinned['number']}")
            self.hint.setText("   ·   ".join(details))
        else:
            self.hint.setText(
                "Выделите заезды с Ctrl или Shift для сравнения."
                if self.rows.rowCount()
                else "Нет заездов по этому фильтру."
                if self.records
                else "Здесь будут ваши заезды PS5 и импортированные эталоны."
            )

    def pin(self):
        s = self.one()
        if not s:
            return
        if not s["track"].strip():
            self.app.notice("Сначала укажите название трассы у выбранного заезда.")
            return
        laps = sorted(
            (lap for lap in self.app.db.laps(s["id"]) if lap["full"]), key=lambda lap: lap["ms"]
        )
        options = [
            f"Круг {lap['number']} · {laptime(lap['ms'])} · {duration(lap['t0'])} от начала"
            for lap in laps
        ]
        if not options:
            self.app.notice("Закрепить можно только полностью записанный круг.")
            return
        option, ok = QInputDialog.getItem(
            self, "Закрепить круг", "Эталон для этой трассы и автомобиля", options, 0, False
        )
        if ok:
            self.pin_lap(s["id"], laps[options.index(option)]["id"])

    def pin_lap(self, sid, lid):
        def saved(_):
            self.app.refresh()
            self.app.notice("Эталон закреплён для этой трассы и автомобиля.")

        self.app.job(lambda db: db.pin_lap(sid, lid), saved)

    def unpin(self):
        s = self.one()
        if s and self.app.db.unpin_lap(s["id"]):
            self.app.refresh()
            self.app.notice("Закрепление снято.")

    def compare_pinned(self):
        s = self.one()
        if not s:
            return
        pinned = self.app.db.pinned_lap(s["car"], s["track"])
        if not pinned:
            self.app.notice("Сначала закрепите круг для этой машины и трассы.")
            return
        page = self.app.compare_page
        page.clear_result()
        token = page.token
        page.state.setText("Сравнение с закреплённым кругом…")
        self.app.go(2)

        def ready(result):
            if token == page.token:
                page.open_result(result, channel="delta")

        def failed(message):
            if token == page.token:
                page.state.setText(message)

        self.app.job(lambda db: reference_comparison(db, s, pinned), ready, failed)

    def lap_log(self):
        s = self.one()
        if not s:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Статус записи · заезд {s['id']}")
        dialog.resize(740, 330)
        lay = QVBoxLayout(dialog)
        lay.addWidget(
            label(
                "Полные круги доступны для анализа. Неполные кадры остаются в записи.",
                "muted",
                True,
            )
        )
        laps = table(["Круг", "Время GT7", "Статус"])
        for lap in self.app.db.laps(s["id"]):
            cells(laps, laps.rowCount(), [lap["number"], laptime(lap["ms"]), lap["note"]])
            item = laps.item(laps.rowCount() - 1, 2)
            item.setToolTip(lap["note"])
        lay.addWidget(laps)
        lay.addLayout(row(None, button("Закрыть", dialog.accept, "quiet")))
        dialog.exec()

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
