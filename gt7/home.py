import time

from PySide6.QtWidgets import QGridLayout

from .analysis import laptime
from .demo import DEMO_NAME, TRACK, circuit
from .settings import car_name
from .widgets import CircuitArt, Metric, Page, button, card, label, row


def stamp(epoch):
    return time.strftime("%d.%m.%Y  %H:%M", time.localtime(epoch))


class Home(Page):
    def __init__(self, app):
        super().__init__("Обзор заезда")
        self.app = app
        self.head.addWidget(button("Демо-заезд", lambda: app.capture("demo")))
        self.head.addWidget(button("Подключить PS5", app.connect_ps5, "primary"))
        self.body.addWidget(label("Выберите консоль для записи или запустите демо-заезд.", "muted"))
        hero, content = card()
        self.hero_kicker = label("ДЕМОНСТРАЦИОННАЯ ТРАССА", "accent")
        self.track = label(TRACK, "title", True)
        self.car = label(DEMO_NAME, "muted", True)
        self.mode = label("Предпросмотр · запись выключена", "small", True)
        from PySide6.QtWidgets import QVBoxLayout

        left = QVBoxLayout()
        left.setSpacing(8)
        left.addStretch()
        for w in (self.hero_kicker, self.track, self.car, self.mode):
            left.addWidget(w)
        left.addStretch()
        self.art = CircuitArt()
        self.art.set_path(circuit()[1])
        split = row()
        split.addLayout(left, 4)
        split.addWidget(self.art, 6)
        content.addLayout(split)
        self.body.addWidget(hero)
        self.metrics = [
            Metric("Заезды", "Записано локально"),
            Metric("Круги", "Полностью записаны"),
            Metric("Лучший круг", "По выбранной трассе"),
        ]
        self.body.addLayout(row(*self.metrics))
        last, lay = card("Последний заезд")
        self.last = label("История пока пуста.", "muted", True)
        self.last_meta = label("Здесь появится запись после выезда на трассу.", "small", True)
        lay.addWidget(self.last)
        lay.addWidget(self.last_meta)
        lay.addStretch()
        lay.addLayout(row(button("Открыть историю", lambda: app.go(6), "quiet"), None))
        radio, lay = card("Гоночный инженер")
        self.note = label("Рекомендации появятся после первого полного круга.", "muted", True)
        lay.addWidget(self.note)
        lay.addStretch()
        lay.addLayout(row(button("Открыть отчёт", lambda: app.go(5), "quiet"), None))
        grid = QGridLayout()
        grid.addWidget(last, 0, 0)
        grid.addWidget(radio, 0, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.body.addLayout(grid)
        self.body.addStretch()
        self.records = []
        self.preview_id = None
        self.recorded_path = []

    def refresh(self, sessions):
        self.records = sessions
        latest = next((s for s in sessions if s["closed"]), None)
        key = latest["id"] if latest else None
        if key != self.preview_id:
            self.preview_id, self.recorded_path = key, []
            if latest and latest["mode"] == "live":

                def outline(db):
                    laps = db.laps(key)
                    complete = [l for l in laps if l["full"]]
                    lap = (
                        min(complete, key=lambda l: l["ms"])
                        if complete
                        else max(laps, key=lambda l: l["t1"] - l["t0"], default=None)
                    )
                    if not lap:
                        return []
                    # Read a single lap; the dashboard only needs its outline.
                    return [
                        (f.x, f.z)
                        for i, f in enumerate(db.frames(lid=lap["id"]))
                        if i % 10 == 0 and f.active
                    ]

                def ready(points):
                    if key == self.preview_id:
                        self.recorded_path = points

                self.app.job(outline, ready)
        if sessions:
            s = sessions[0]
            self.last.setText(f"{s['track'] or 'Трасса без названия'}  ·  {car_name(s['car'])}")
            self.last_meta.setText(
                f"{stamp(s['started'])}   ·   {'Демо' if s['mode'] == 'demo' else 'PS5'}   ·   Кругов {s['laps']}"
            )
            notes = self.app.db.notes(s["id"], 1)
            self.note.setText(
                notes[0]["text"] if notes else s["report"][:200] or "Инженер собирает данные круга."
            )
        else:
            self.last.setText("История пока пуста.")
            self.last_meta.setText("Сохранённые заезды появятся здесь.")
            self.note.setText("Для рекомендаций нужен полный круг.")

    def render(self, v, d, trail):
        f = v.frame
        latest = self.records[0] if self.records else None
        track, mode = v.track, "demo" if v.demo else "live"
        if f and v.mode != "idle":
            self.hero_kicker.setText(
                "ДЕМО · СИМУЛЯЦИЯ"
                if v.demo
                else "ЗАПИСЬ · ПОВТОР"
                if v.mode == "replay"
                else "ТЕЛЕМЕТРИЯ PS5"
            )
            self.track.setText(v.track or "Трасса без названия")
            self.car.setText(car_name(f.car))
            self.mode.setText(f"{v.status}   ·   Круг {f.lap}")
            xy = circuit()[1] if v.demo else [(p[0], p[1]) for p in trail]
            self.art.set_path(xy, (f.x, f.z))
        elif v.mode == "live":
            self.hero_kicker.setText("ПОДКЛЮЧЕНИЕ PS5")
            self.track.setText(v.track or "Ожидание заезда")
            self.car.setText(v.status)
            self.mode.setText("Приём UDP 33740")
            self.art.set_path([])
        elif latest:
            mode, track = latest["mode"], latest["track"]
            self.hero_kicker.setText("ПОСЛЕДНИЙ ЗАЕЗД · " + ("ДЕМО" if mode == "demo" else "PS5"))
            self.track.setText(track or "Трасса без названия")
            self.car.setText(car_name(latest["car"]))
            self.mode.setText(
                stamp(latest["started"]) + "   ·   " + (latest["reason"] or "Идёт запись")
            )
            self.art.set_path(circuit()[1] if mode == "demo" else self.recorded_path)
        else:
            self.hero_kicker.setText("ДЕМОНСТРАЦИОННАЯ ТРАССА")
            self.track.setText(TRACK)
            self.car.setText(DEMO_NAME)
            self.mode.setText("Предпросмотр · запись выключена")
            self.art.set_path(circuit()[1])
        matching = [s for s in self.records if s["mode"] == mode]
        self.metrics[0].value.setText(str(len(matching)))
        self.metrics[1].value.setText(str(sum(s["laps"] for s in matching)))
        self.metrics[0].detail.setText("Демо-заезды" if mode == "demo" else "Заезды на PS5")
        self.metrics[1].detail.setText("Демо-круги" if mode == "demo" else "Полные круги PS5")
        current_sid = latest["id"] if v.mode == "idle" and latest else v.sid
        records = [
            s
            for s in matching
            if s["best"] and (s["track"] == track if track else s["id"] == current_sid)
        ]
        self.metrics[2].detail.setText("По выбранной трассе" if track else "В текущем заезде")
        self.metrics[2].value.setText(laptime(min((s["best"] for s in records), default=None)))
