import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QProgressBar, QVBoxLayout, QWidget

from .analysis import laptime
from .widgets import (
    ACCENT,
    MINT,
    MUTED,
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


def telemetry_alerts(frame, tyre_limit, lap_issue, *, qualifier=False):
    alerts = []
    if frame.flags & 4:
        alerts.append("GT7 загружает трассу")
    if frame.flags & 2:
        alerts.append("Игра на паузе")
    if not qualifier and frame.tank > 0 and frame.fuel / frame.tank < 0.06:
        alerts.append("В баке меньше 6 % топлива")
    if not qualifier and tyre_limit and max(frame.tyres) >= tyre_limit:
        alerts.append(f"Температура шин выше заданных {tyre_limit} °C")
    if lap_issue:
        alerts.append(lap_issue)
    if frame.shift and frame.rpm >= frame.shift:
        alerts.append("Переключите передачу")
    return alerts


def delta_caption(view):
    if view.pinned_delta:
        return "К закреплённому эталону"
    if view.weekly_delta:
        return "К записанному кругу недели"
    return "К лучшему кругу заезда"


class DrivingDisplay(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        timer, self.timer_value, self.lap = self.panel("ТЕКУЩИЙ КРУГ")
        difference, self.delta_value, self.baseline = self.panel("РАЗНИЦА НА ДИСТАНЦИИ")
        layout.addLayout(row(timer, difference))
        status, status_layout = card()
        self.alert = label("", "driverAlert", True)
        self.alert.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_layout.addWidget(self.alert)
        layout.addWidget(status)
        layout.addStretch()

    @staticmethod
    def panel(name):
        box, lay = card()
        lay.setContentsMargins(18, 22, 18, 22)
        caption = label(name, "caption")
        value = label("—", "driverValue")
        detail = label("", "muted", True)
        for widget in (caption, value, detail):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(widget)
        return box, value, detail

    def render(self, view, diagnostics, tyre_limit):
        frame = view.frame if view.mode != "idle" else None
        connected = view.mode not in ("live", "qualifying", "leaderboard") or bool(diagnostics.host)
        available = frame is not None and connected
        elapsed = view.elapsed if available else None
        difference = view.delta if available else None
        self.timer_value.setText(laptime(elapsed * 1000 if elapsed is not None else None))
        self.delta_value.setText(f"{difference:+.3f} с" if difference is not None else "—")
        color = MUTED if difference is None else ACCENT if difference > 0 else MINT
        self.delta_value.setStyleSheet(f"color:{color};")
        self.baseline.setText(delta_caption(view))
        if available:
            laps = f"Круг {frame.lap}" if frame.lap > 0 else "Круг"
            if not view.qualifier and frame.total_laps >= frame.lap > 0:
                laps += f" из {frame.total_laps}"
            if frame.clock_ms is None and elapsed is not None:
                laps += " · время по записи"
            self.lap.setText(laps)
        else:
            self.lap.setText("Ожидание данных" if view.mode != "idle" else "Заезд не записывается")

        if not available:
            message, color = view.lap_issue or view.status, MUTED
        elif view.paused and view.mode == "replay":
            message, color = "Воспроизведение на паузе", MUTED
        else:
            alerts = telemetry_alerts(frame, tyre_limit, view.lap_issue, qualifier=view.qualifier)
            if alerts:
                message, color = alerts[0], ACCENT
            elif view.mode in ("live", "qualifying") and not frame.active:
                message, color = "Ожидание выезда на трассу", MUTED
            else:
                message, color = "Телеметрия в норме", MINT
        self.alert.setText(message)
        self.alert.setStyleSheet(f"color:{color};")


class Cockpit(Page):
    def __init__(self, app):
        super().__init__("Живая телеметрия")
        self.app = app
        self.display_title = self.head.itemAt(0).widget()
        self.map_action = button("Карта трассы", lambda: app.go(3), "quiet")
        self.head.addWidget(self.map_action)
        self.drive_action = button("За рулём", self.toggle_driving, "primary")
        self.drive_action.setToolTip("Переключить режим за рулём (F2)")
        self.head.addWidget(self.drive_action)
        self.full_display = QWidget()
        full_layout = QVBoxLayout(self.full_display)
        full_layout.setContentsMargins(0, 0, 0, 0)
        full_layout.setSpacing(self.body.spacing())
        self.body.addWidget(self.full_display)
        self.driving_display = DrivingDisplay()
        self.body.addWidget(self.driving_display)
        self.driving_display.hide()
        self.driving = False
        self.warning = label("Ожидание пакетов PS5", "accent", True)
        full_layout.addWidget(self.warning)
        self.speed = Metric("Скорость", "км/ч")
        self.gear = Metric("Передача", "Текущая")
        self.rpm = Metric("Двигатель", "об/мин")
        self.delta = Metric("Разница", "К лучшему на дистанции")
        full_layout.addLayout(row(self.speed, self.gear, self.rpm, self.delta))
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
        full_layout.addWidget(power)
        self.lap = Metric("Текущий круг", "Время круга")
        self.best = Metric("Лучший круг", "По таймеру игры")
        self.week_best = Metric("Время недели", "Квалификация · локально")
        self.week_best.hide()
        self.fuel = Metric("Топливо", "Остаток в баке")
        full_layout.addLayout(row(self.lap, self.best, self.fuel, self.week_best))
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
        full_layout.addLayout(row(wheels, pedals))
        self.diagnostics = label("", "mono", True)
        full_layout.addWidget(self.diagnostics)

    def toggle_driving(self):
        self.set_driving(not self.driving)

    def set_driving(self, enabled):
        self.driving = enabled
        self.full_display.setVisible(not self.driving)
        self.driving_display.setVisible(self.driving)
        self.map_action.setVisible(not self.driving)
        self.display_title.setText("За рулём" if self.driving else "Живая телеметрия")
        self.drive_action.setText("Полная телеметрия" if self.driving else "За рулём")
        self.app.tick()

    def render(self, v, d, series, session):
        tyre_limit = self.app.cfg.values["tyre_limit"]
        if self.driving:
            self.driving_display.render(v, d, tyre_limit)
            return
        self.diagnostics.setText(
            f"{v.status}  ·  {d.host or '—'}  ·  {d.hz:.1f} Гц  ·  Формат {d.fmt}  ·  "
            f"Принято {d.received}  ·  Пропуски {d.missing}  ·  Повторы / поздние {d.late}  ·  "
            f"Ошибки {d.invalid}  ·  Переполнение {v.dropped}"
            if v.mode != "replay"
            else f"Локальная запись  ·  {v.playhead:.1f} / {v.duration:.1f} с"
        )
        self.delta.detail.setText(delta_caption(v))
        f = v.frame
        self.fuel.setVisible(not v.qualifier)
        self.week_best.setVisible(v.qualifier and v.mode == "qualifying")
        self.week_best.value.setText(laptime(v.qualifying_ms))
        if f is None:
            self.warning.setText(v.lap_issue or v.status)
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
        alerts = telemetry_alerts(f, tyre_limit, v.lap_issue, qualifier=v.qualifier)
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
            f"Круг {f.lap}"
            + (f" / {f.total_laps}" if not v.qualifier and f.total_laps > 0 else "")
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
