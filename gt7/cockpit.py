import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QProgressBar, QWidget

from .analysis import laptime
from .widgets import (
    ACCENT,
    MINT,
    Metric,
    Page,
    button,
    card,
    cells,
    label,
    plot,
    row,
    table,
)


class ShiftLights(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(15)
        self.ratio = 0
        self.warning = False

    def set_rpm(self, rpm, shift, limit):
        target = min(1, max(0, rpm / limit)) if limit else 0
        self.ratio += (target - self.ratio) * 0.47
        self.warning = bool(shift and rpm >= shift)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        n = 26
        pitch = self.width() / n
        for i in range(n):
            color = MINT if i < n * 0.72 else "#eec469" if i < n * 0.87 else ACCENT
            if self.warning and i >= n * 0.8:
                color = "#ff916c"
            elif i / n >= self.ratio:
                color = "#29353c"
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(i * pitch, 2, max(1, pitch - 3), 10), 2, 2)


class Cockpit(Page):
    def __init__(self, app):
        super().__init__("Живая телеметрия")
        self.app = app
        self.head.addWidget(button("Карта трассы", lambda: app.go(3), "quiet"))
        self.warning = label("Ожидание пакетов PS5", "accent", True)
        self.body.addWidget(self.warning)
        self.speed = Metric("Скорость", "км/ч")
        self.gear = Metric("Передача", "Текущая")
        self.rpm = Metric("Двигатель", "об/мин")
        self.delta = Metric("Разница", "К лучшему на дистанции")
        self.body.addLayout(row(self.speed, self.gear, self.rpm, self.delta))
        power, lay = card()
        self.lights = ShiftLights()
        self.throttle, self.brake = QProgressBar(), QProgressBar()
        self.brake.setProperty("brake", "true")
        self.throttle.setValue(0)
        self.brake.setValue(0)
        self.throttle.setFormat("%v %")
        self.brake.setFormat("%v %")
        lay.addLayout(row(label("ИНДИКАТОР ПЕРЕКЛЮЧЕНИЯ", "caption"), None))
        lay.addWidget(self.lights)
        lay.addLayout(row(label("Газ"), self.throttle, label("Тормоз"), self.brake))
        self.body.addWidget(power)
        self.lap = Metric("Текущий круг", "Время круга")
        self.best = Metric("Лучший круг", "По таймеру игры")
        self.fuel = Metric("Топливо", "Остаток в баке")
        self.body.addLayout(row(self.lap, self.best, self.fuel))
        wheels, lay = card("Колёса и подвеска")
        self.wheels = table(["Колесо", "Шина, °C", "Вращение, рад/с", "Подвеска, мм"])
        for i, k in enumerate(
            ("Переднее левое", "Переднее правое", "Заднее левое", "Заднее правое")
        ):
            cells(self.wheels, i, [k, "—", "—", "—"])
        self.wheels.setFixedHeight(161)
        lay.addWidget(self.wheels)
        self.steer = label("Руль —   ·   Координаты —", "mono", True)
        lay.addWidget(self.steer)
        pedals, lay2 = card("Работа педалями")
        lay2.addWidget(label("Газ  /  тормоз     ·     последние секунды", "small"))
        self.chart = plot("Время, с", "%")
        self.chart.setYRange(0, 100, padding=0.05)
        self.gas_line = self.chart.plot(pen=pg.mkPen(MINT, width=2))
        self.brake_line = self.chart.plot(pen=pg.mkPen(ACCENT, width=2))
        lay2.addWidget(self.chart)
        self.body.addLayout(row(wheels, pedals))
        self.diagnostics = label("", "mono", True)
        self.body.addWidget(self.diagnostics)

    def render(self, v, d, series, session):
        self.diagnostics.setText(
            f"{v.status}  ·  {d.host or '—'}  ·  {d.hz:.1f} Гц  ·  Формат {d.fmt}  ·  "
            f"Принято {d.received}  ·  Пропуски {d.missing}  ·  Повторы / поздние {d.late}  ·  "
            f"Ошибки {d.invalid}  ·  Переполнение {v.dropped}"
            if v.mode != "replay"
            else f"Локальная запись  ·  {v.playhead:.1f} / {v.duration:.1f} с"
        )
        self.delta.detail.setText(
            "К закреплённому эталону" if v.pinned_delta else "К лучшему на дистанции"
        )
        f = v.frame
        if f is None:
            self.warning.setText(v.status)
            for m in (self.speed, self.gear, self.rpm, self.delta, self.lap, self.best, self.fuel):
                m.value.setText("—")
            self.throttle.setValue(0)
            self.brake.setValue(0)
            self.lights.set_rpm(0, 0, 0)
            self.steer.setText("Руль —   ·   Координаты —")
            for r in range(4):
                for c in range(1, 4):
                    self.wheels.item(r, c).setText("—")
            self.gas_line.clear()
            self.brake_line.clear()
            return
        alerts = []
        if f.flags & 2:
            alerts.append("Игра на паузе")
        if f.shift and f.rpm >= f.shift:
            alerts.append("Переключите передачу")
        threshold = self.app.cfg.values["tyre_limit"]
        if threshold and max(f.tyres) >= threshold:
            alerts.append(f"Температура выше заданных {threshold} °C")
        if f.tank > 0 and f.fuel / f.tank < 0.06:
            alerts.append("В баке меньше 6 % топлива")
        if v.lap_issue:
            alerts.append(v.lap_issue)
        self.warning.setText("   /   ".join(alerts) or v.status)
        self.speed.value.setText(f"{f.kmh:.0f}")
        self.gear.value.setText("R" if f.gear == 0 else "—" if f.gear == 15 else str(f.gear))
        self.rpm.value.setText(f"{f.rpm:.0f}")
        self.delta.value.setText(f"{v.delta:+.3f} с" if v.delta is not None else "—")
        self.lights.set_rpm(f.rpm, f.shift, f.limiter)
        self.throttle.setValue(round(f.throttle))
        self.brake.setValue(round(f.brake))
        self.lap.value.setText(laptime(v.elapsed * 1000 if v.elapsed is not None else None))
        self.lap.detail.setText(
            f"Круг {f.lap} / {f.total_laps if f.total_laps > 0 else '—'}"
            + (" · оценка" if f.clock_ms is None and v.elapsed is not None else "")
        )
        self.best.value.setText(laptime(f.best_ms))
        self.best.detail.setText(f"Предыдущий  {laptime(f.last_ms)}")
        self.fuel.value.setText(f"{f.fuel:.1f} л" if f.tank > 0 else "—")
        burn = session["burn"] if session else None
        self.fuel.detail.setText(
            (f"Из {f.tank:.0f} л" if f.tank > 0 else "Нет данных о баке")
            + (f"  ·  {burn:.2f} л/круг" if burn else "")
        )
        for r in range(4):
            for c, value in enumerate((f.tyres[r], f.wheels[r], f.suspension[r]), 1):
                self.wheels.item(r, c).setText(f"{value:.1f}")
        steer = f"{f.steering:+.1f}°" if f.steering is not None else "—"
        self.steer.setText(f"Руль {steer}   ·   X {f.x:.1f}  Y {f.y:.1f}  Z {f.z:.1f} м")
        if series:
            x = [s[0] - series[-1][0] for s in series]
            self.gas_line.setData(x, [s[2] for s in series])
            self.brake_line.setData(x, [s[3] for s in series])
