from datetime import datetime, timedelta

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFormLayout, QSpinBox

from .archive_ui import duration, fill_sessions
from .strategy import forecast
from .widgets import Page, button, card, cells, label, row, table


def spin(low, high, value, suffix="", decimals=None):
    w = QSpinBox() if decimals is None else QDoubleSpinBox()
    if decimals is not None:
        w.setDecimals(decimals)
        w.setSingleStep(10 ** (-decimals) if decimals < 2 else 0.1)
    w.setRange(low, high)
    w.setValue(value)
    w.setSuffix(suffix)
    w.setKeyboardTracking(False)
    return w


class StrategyPage(Page):
    def __init__(self, app):
        super().__init__("Гоночная стратегия")
        self.app = app
        self.session = QComboBox()
        self.load = button("Из телеметрии", self.take)
        self.body.addLayout(row(label("Заезд"), self.session, self.load))
        inputs, lay = card("Параметры сценария")
        grid = QFormLayout()
        self.lap = spin(1, 999, 1)
        self.remaining = spin(0, 999, 10, " круг.", 2)
        self.fuel = spin(0, 1000, 25, " л", 2)
        self.tank = spin(0.1, 1000, 65, " л", 1)
        self.burn = spin(0, 100, 0, " л/круг", 2)
        self.burn.setSpecialValueText("По записям")
        self.pace = spin(0, 9999, 0, " с", 2)
        self.pace.setSpecialValueText("По записям")
        for name, w in (
            ("Текущий круг", self.lap),
            ("До финиша, включая часть круга", self.remaining),
            ("Топливо сейчас", self.fuel),
            ("Ёмкость бака", self.tank),
            ("Расход вручную", self.burn),
            ("Темп вручную", self.pace),
        ):
            grid.addRow(name, w)
        lay.addLayout(grid)
        options, lay = card("Сценарии пит-стопов")
        grid = QFormLayout()
        self.stops_a = spin(0, 30, 0)
        self.stops_b = spin(0, 30, 1)
        self.pit = spin(0, 1000, 25, " с", 1)
        self.margin = spin(1, 90, 5, " %")
        for name, w in (
            ("Остановок · план А", self.stops_a),
            ("Остановок · план Б", self.stops_b),
            ("Потеря за одну остановку", self.pit),
            ("Минимальный разброс", self.margin),
        ):
            grid.addRow(name, w)
        lay.addLayout(grid)
        lay.addWidget(
            label(
                "Укажите потерю на въезд, обслуживание и выезд. Диапазон охватывает наблюдаемый разброс и заданный запас.",
                "muted",
                True,
            )
        )
        lay.addStretch()
        self.body.addLayout(row(inputs, options))
        self.info = label("", "muted", True)
        self.body.addWidget(self.info)
        self.result = table(["Показатель", "План А", "План Б"])
        self.result.setMinimumHeight(280)
        self.body.addWidget(self.result)
        self.burns, self.paces = [], []
        for w in (
            self.lap,
            self.remaining,
            self.fuel,
            self.tank,
            self.burn,
            self.pace,
            self.stops_a,
            self.stops_b,
            self.pit,
            self.margin,
        ):
            w.valueChanged.connect(self.calc)
        self.session.currentIndexChanged.connect(self.samples)
        self.sessions = []
        self.calc()

    def refresh(self, records):
        self.sessions = records
        fill_sessions(self.session, records)
        self.samples()

    def samples(self):
        laps = self.app.db.laps(self.session.currentData()) if self.session.currentData() else []
        self.burns = [l["fuel"] for l in laps if l["full"] and l["fuel"]]
        self.paces = [l["ms"] / 1000 for l in laps if l["full"] and l["ms"]]
        self.calc()

    def take(self):
        sid = self.session.currentData()
        if not sid:
            self.info.setText("Выберите записанную сессию или заполните значения вручную.")
            return
        v, _ = self.app.rt.state()
        if v.mode in ("live", "replay") and v.sid == sid and v.frame:
            self.apply(v.frame)
        else:

            def last(db):
                r = db.db.execute(
                    "SELECT first FROM blocks WHERE sid=? ORDER BY id DESC LIMIT 1", (sid,)
                ).fetchone()
                return list(db.frames(sid=sid, after=r[0]))[-1] if r else None

            self.app.job(
                last, lambda f: self.apply(f) if self.session.currentData() == sid else None
            )

    def apply(self, f):
        if not f:
            self.info.setText("В заезде нет кадров.")
            return
        self.fuel.setValue(f.fuel)
        if f.tank > 0:
            self.tank.setValue(f.tank)
        self.lap.setValue(max(1, min(f.lap, f.total_laps) if f.total_laps > 0 else f.lap))
        if f.total_laps >= f.lap > 0:
            frac = (
                min(0.99, (f.clock_ms or 0) / 1000 / (sum(self.paces) / len(self.paces)))
                if self.paces
                else 0
            )
            self.remaining.setValue(max(0.01, f.total_laps - f.lap + 1 - frac))
        else:
            self.remaining.setValue(0)
        self.calc()

    def calc(self):
        self.result.setRowCount(0)
        if self.remaining.value() <= 0:
            self.info.setText(
                "Заезд завершён или дистанция не указана. Введите оставшиеся круги для своего сценария."
            )
            return
        params = dict(
            laps=self.remaining.value(),
            current_lap=self.lap.value(),
            fuel=self.fuel.value(),
            tank=self.tank.value(),
            burns=self.burns,
            paces=self.paces,
            pit_seconds=self.pit.value(),
            manual_burn=self.burn.value() or None,
            manual_pace=self.pace.value() or None,
            margin=self.margin.value() / 100,
        )
        try:
            plans = [forecast(**params, stops=w.value()) for w in (self.stops_a, self.stops_b)]
        except ValueError as exc:
            self.info.setText(str(exc))
            return
        self.info.setText(
            f"Источник расхода · {'ручной ввод' if params['manual_burn'] else str(len(self.burns)) + ' полных кругов'}. "
            "Дозаправка возможна до ёмкости бака. Оценка времени предполагает сохранение темпа."
        )

        def format_plan(p):
            finish = "—"
            if p.range_seconds:
                now = datetime.now()
                finish = "–".join(
                    (now + timedelta(seconds=t)).strftime("%H:%M:%S") for t in p.range_seconds
                )
            return [
                ("Расход, л/круг", f"{p.burn:.2f}  ({p.burn_range[0]:.2f}–{p.burn_range[1]:.2f})"),
                (
                    "Запас, круги",
                    f"{p.laps_left:.1f}  ({p.range_laps[0]:.1f}–{p.range_laps[1]:.1f})",
                ),
                (
                    "Нужно до финиша, л",
                    f"{p.required:.1f}  ({p.range_required[0]:.1f}–{p.range_required[1]:.1f})",
                ),
                ("Дефицит до финиша, л", f"{p.extra:.1f}"),
                ("Экономия без пит-стопа", f"{p.save_pct:.1f} %"),
                (
                    "Первый пит по запасу",
                    ("Топлива до пита мало" if not p.pit_reachable else f"Конец круга {p.pit_lap}")
                    if p.pit_lap
                    else "До финиша хватит",
                ),
                (
                    "Время с остановками",
                    duration(p.seconds) if p.seconds is not None else "Нужен темп",
                ),
                ("Финиш от текущего времени", finish),
                (
                    "Топливо с учётом разброса",
                    "Хватит" if p.feasible else "План не покрывает дистанцию",
                ),
            ]

        for i, (a, b) in enumerate(zip(*(format_plan(p) for p in plans))):
            cells(self.result, i, [a[0], a[1], b[1]])
