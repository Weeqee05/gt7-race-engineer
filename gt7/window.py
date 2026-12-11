import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from queue import Empty
from time import monotonic, strftime

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .archive_ui import CoachPage, History, duration
from .cockpit import Cockpit
from .compare_ui import ComparePage, MapPage
from .home import Home
from .leaderboard import parse_result
from .local_voice import Radio
from .progress_ui import Stats
from .qualification_ui import QualificationPage
from .runtime import Runtime
from .settings import ASSETS
from .setup_ui import SettingsPage
from .storage import Archive
from .strategy_ui import StrategyPage
from .widgets import ACCENT, MINT, MUTED, TimelineSlider, button, icon, label, row

PAGES = (
    ("home", "Главная"),
    ("live", "Живая телеметрия"),
    ("compare", "Анализ кругов"),
    ("map", "Карта трассы"),
    ("strategy", "Гоночная стратегия"),
    ("radio", "Гоночный инженер"),
    ("history", "История гонок"),
    ("stats", "Статистика"),
    ("settings", "Настройки"),
    ("qualify", "Квалификация Sport"),
)
QUALIFICATION_PAGE = len(PAGES) - 1


class Delivery(QObject):
    ready = Signal(object, object)


class Window(QMainWindow):
    def __init__(self, cfg, db):
        super().__init__()
        self.cfg, self.db = cfg, db
        self.folder = db.path.parent
        self.rt = Runtime(self.folder)
        self.radio = Radio(self)
        self.radio.configure(cfg.values)
        self.pool = ThreadPoolExecutor(2, thread_name_prefix="gt7-analysis")
        self.delivery = Delivery(self)
        self.delivery.ready.connect(self.deliver, Qt.ConnectionType.QueuedConnection)
        self.exiting = False
        self.session_cache = {}
        self.last_revision = -1
        self.count = 0
        self.alert_until = 0
        self.setWindowTitle("GT7 Race Engineer")
        self.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
        self.setMinimumSize(930, 590)
        self.resize(1330, 890)
        self.shell = QWidget()
        self.shell.setObjectName("shell")
        self.setCentralWidget(self.shell)
        shell = QHBoxLayout(self.shell)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(215)
        left = QVBoxLayout(rail)
        left.setContentsMargins(12, 19, 12, 13)
        left.setSpacing(3)
        logo = label()
        logo.setPixmap(QIcon(str(ASSETS / "icon.png")).pixmap(41, 41))
        wordmark = label("GT7", "h2")
        wordmark.setStyleSheet("font-size:23px;font-weight:750;")
        sub = label("RACE ENGINEER", "caption")
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(wordmark)
        brand.addWidget(sub)
        left.addLayout(row(logo, brand, None))
        left.addSpacing(22)
        self.nav = [None] * len(PAGES)
        self.group = QButtonGroup(self)
        for i in (0, 1, QUALIFICATION_PAGE, *range(2, QUALIFICATION_PAGE)):
            key, title = PAGES[i]
            if i in (0, 5, 8):
                if i:
                    left.addSpacing(12)
                section = label({0: "ПИТ-УОЛЛ", 5: "АНАЛИТИКА", 8: "СИСТЕМА"}[i], "caption")
                section.setContentsMargins(11, 3, 0, 5)
                left.addWidget(section)
            nav = button("  " + title, lambda idx=i: self.go(idx), "nav")
            nav.setCheckable(True)
            nav.setIcon(icon(key))
            nav.setIconSize(QSize(18, 18))
            nav.setMinimumHeight(35)
            self.group.addButton(nav, i)
            self.nav[i] = nav
            left.addWidget(nav)
        left.addStretch()
        self.disk = label("●   Локальное хранение", "small")
        self.disk.setContentsMargins(10, 3, 0, 2)
        left.addWidget(self.disk)
        shell.addWidget(rail)
        right = QVBoxLayout()
        right.setSpacing(0)
        right.setContentsMargins(0, 0, 0, 0)
        shell.addLayout(right, 1)
        top = QFrame()
        top.setObjectName("topbar")
        top.setFixedHeight(47)
        bar = QHBoxLayout(top)
        bar.setContentsMargins(23, 0, 18, 0)
        self.breadcrumb = label("Рабочее место   /   Главная", "muted")
        self.badge = label("●   Консоль отключена", "small")
        self.clock = label("", "mono")
        full = button("", self.fullscreen, "icon")
        full.setIcon(icon("full"))
        full.setToolTip("Полный экран · F11")
        bar.addWidget(self.breadcrumb)
        bar.addStretch()
        bar.addWidget(self.badge)
        bar.addSpacing(12)
        bar.addWidget(self.clock)
        bar.addWidget(full)
        right.addWidget(top)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        self.home = Home(self)
        self.live = Cockpit(self)
        self.map_page = MapPage(self)
        self.compare_page = ComparePage(self)
        self.strategy = StrategyPage(self)
        self.engineer = CoachPage(self)
        self.history = History(self)
        self.stats = Stats(self)
        self.settings = SettingsPage(self)
        self.qualification = QualificationPage(self)
        for page in (
            self.home,
            self.live,
            self.compare_page,
            self.map_page,
            self.strategy,
            self.engineer,
            self.history,
            self.stats,
            self.settings,
            self.qualification,
        ):
            scroller = QScrollArea()
            scroller.setWidgetResizable(True)
            scroller.setWidget(page)
            self.stack.addWidget(scroller)
        self.toast = label("", "accent", True)
        self.toast.setContentsMargins(23, 5, 10, 6)
        self.toast.hide()
        right.addWidget(self.toast)
        self.transport = QFrame()
        self.transport.setObjectName("transport")
        band = QHBoxLayout(self.transport)
        band.setContentsMargins(20, 7, 14, 7)
        self.source_title = label("", "accent")
        self.pause = button("Пауза", self.toggle_pause, "quiet")
        self.play_time = label("", "mono")
        self.slider = TimelineSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 10000)
        self.slider.sliderReleased.connect(self.seek)
        self.rates = QComboBox()
        for v in (0.25, 0.5, 1, 2, 4, 8):
            self.rates.addItem(f"×{v:g}", v)
        self.rates.setCurrentIndex(2)
        self.rates.currentIndexChanged.connect(self.change_rate)
        self.stop_btn = button("Остановить", self.stop, "quiet")
        self.stream_text = label("", "muted")
        for w in (
            self.source_title,
            self.stream_text,
            self.pause,
            self.play_time,
            self.slider,
            self.rates,
        ):
            band.addWidget(w)
        band.addStretch()
        band.addWidget(self.stop_btn)
        self.transport.hide()
        right.addWidget(self.transport)
        self.shortcuts = [
            QShortcut(QKeySequence("F2"), self, activated=self.toggle_driving),
            QShortcut(QKeySequence("F11"), self, activated=self.fullscreen),
            QShortcut(QKeySequence("Esc"), self, activated=self.exit_fullscreen),
        ]
        self.go(0)
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(40)
        self.tick()

    def go(self, i):
        self.stack.setCurrentIndex(i)
        self.nav[i].setChecked(True)
        for n, nav in enumerate(self.nav):
            nav.setIcon(icon(PAGES[n][0], ACCENT if n == i else MUTED))
        self.breadcrumb.setText("Рабочее место   /   " + PAGES[i][1])

    def fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def exit_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()

    def move_screen(self, i):
        screens = QApplication.screens()
        if 0 <= i < len(screens):
            full = self.isFullScreen()
            self.showNormal()
            self.windowHandle().setScreen(screens[i])
            bounds = screens[i].availableGeometry()
            self.resize(min(self.width(), bounds.width()), min(self.height(), bounds.height()))
            self.move(bounds.center() - self.rect().center())
            if full:
                self.showFullScreen()

    def notice(self, msg):
        self.toast.setText(str(msg))
        self.alert_until = monotonic() + 7
        self.toast.show()

    def job(self, action, ready, failed=None):
        def run():
            try:
                with closing(Archive(self.folder)) as db:
                    result = action(db)
                self.delivery.ready.emit(ready, result)
            except Exception as exc:
                logging.getLogger(__name__).info("Операция: %s", exc)
                self.delivery.ready.emit(failed or self.notice, str(exc))

        self.pool.submit(run)

    @Slot(object, object)
    def deliver(self, callback, result):
        if not self.exiting:
            callback(result)

    def refresh(self):
        sessions = [
            s for s in self.db.sessions() if s["mode"] in ("live", "reference", "qualifying")
        ]
        self.qualification.refresh()
        self.session_cache = {s["id"]: s for s in sessions}
        for page in (
            self.home,
            self.history,
            self.stats,
            self.compare_page,
            self.strategy,
            self.engineer,
        ):
            page.refresh(
                sessions
                if page in (self.home, self.history, self.compare_page)
                else [
                    s
                    for s in sessions
                    if s["mode"] == "live" or (page is self.engineer and s["mode"] == "qualifying")
                ]
            )

    def toggle_driving(self):
        enabled = self.stack.currentIndex() != 1 or not self.live.driving
        self.go(1)
        self.live.set_driving(enabled)

    def connect_ps5(self):
        self.capture("live")

    def open_qualification(self):
        self.go(QUALIFICATION_PAGE)

    def capture(self, mode, *, event=None):
        self.radio.pending.clear()
        self.rt.start(mode, self.cfg.values, event=event)
        self.go(1)
        self.tick()

    def record_leaderboard(self):
        if self.rt.state()[0].mode != "idle":
            self.notice("Остановите текущую запись или воспроизведение.")
            return
        track, ok = QInputDialog.getText(
            self, "Запись повтора из рейтинга", "Название трассы", text=self.cfg.values["track"]
        )
        if not ok:
            return
        value, ok = QInputDialog.getText(
            self,
            "Запись повтора из рейтинга",
            "Введите время круга из таблицы лидеров (например, 1:32.456).",
        )
        if not ok:
            return
        try:
            result = parse_result(value)
        except ValueError as exc:
            self.notice(str(exc))
            return
        driver, ok = QInputDialog.getText(
            self, "Запись повтора из рейтинга", "Имя гонщика (необязательно)."
        )
        if ok:
            self.radio.pending.clear()
            self.rt.start_leaderboard(
                {**self.cfg.values, "track": track.strip()[:100]}, driver, result
            )
            self.go(1)
            self.tick()
            self.notice("Запустите полный повтор гонщика на PS5 и досмотрите до финиша.")

    def play(self, s):
        if not s["closed"]:
            self.notice("Завершите запись перед повтором.")
            return
        self.radio.pending.clear()
        self.rt.start_replay(s, self.rates.currentData())
        self.go(1)
        self.tick()

    def seek_active_replay(self, sid, position):
        player = self.rt.replay
        if player and player.sid == sid and self.rt.state()[0].mode == "replay":
            player.control(position=position, paused=True)
            return True
        return False

    def play_comparison_point(self, sid, position):
        state, _ = self.rt.state()
        if state.mode in ("live", "qualifying", "leaderboard"):
            self.notice("Остановите запись PS5 перед просмотром повтора.")
            return
        if self.seek_active_replay(sid, position):
            return
        session = self.db.session(sid)
        if not session or not session["closed"]:
            self.notice("Повтор доступен после завершения заезда.")
            return
        self.radio.pending.clear()
        self.rt.start_replay(session, self.rates.currentData(), position=position, paused=True)
        self.tick()

    def stop(self):
        self.rt.stop()
        self.radio.pending.clear()
        if self.radio.engine:
            self.radio.engine.stop()
        self.tick()

    def toggle_pause(self):
        if self.rt.replay:
            v, _ = self.rt.state()
            if v.paused and v.playhead >= v.duration:
                self.rt.replay.control(position=0, paused=False)
            else:
                self.rt.replay.control(paused=not v.paused)

    def change_rate(self):
        if self.rt.replay:
            self.rt.replay.control(speed=self.rates.currentData())

    def seek(self):
        if self.rt.replay:
            self.rt.replay.control(position=self.rt.replay.duration * self.slider.value() / 10000)

    def tick(self):
        v, d = self.rt.state()
        if self.last_revision != v.revision:
            self.last_revision = v.revision
            self.refresh()
        self.count += 1
        page = self.stack.currentIndex()
        if page == 1:
            series = [] if self.live.driving else self.rt.charts()[1]
            self.live.render(v, d, series, self.session_cache.get(v.sid))
        elif page in (0, 3) and self.count % 6 == 1:
            trail, _ = self.rt.charts()
            if page == 0:
                self.home.render(v, d, trail)
            else:
                self.map_page.render(trail, v.frame)
        self.clock.setText(strftime("%H:%M"))
        replay = v.mode == "replay"
        if replay and page in (2, 3) and self.count % 3 == 0:
            self.compare_page.follow_replay(v)
        recording_reference = v.mode == "leaderboard"
        self.badge.setText(
            "●   "
            + (
                "Повтор записи"
                if replay
                else "Запись повтора PS5"
                if recording_reference
                else (d.host or "Ожидание PS5")
                if v.mode in ("live", "qualifying")
                else "Консоль отключена"
            )
        )
        self.badge.setStyleSheet(
            f"color:{MINT if v.mode in ('live', 'qualifying') and d.host else MUTED}"
        )
        self.transport.setVisible(v.mode != "idle")
        source = self.session_cache.get(v.sid)
        self.source_title.setText(
            ("ЭТАЛОН · ПОВТОР" if source and source["mode"] == "reference" else "ПОВТОР")
            if replay
            else "ЭТАЛОН · ЗАПИСЬ"
            if recording_reference
            else "PS5 · КВАЛИФИКАЦИЯ"
            if v.mode == "qualifying"
            else "PS5 · LIVE"
        )
        self.stream_text.setVisible(not replay)
        self.stream_text.setText(v.status)
        for w in (self.pause, self.play_time, self.slider, self.rates):
            w.setVisible(replay)
        if replay:
            self.pause.setText("Продолжить" if v.paused else "Пауза")
            self.play_time.setText(duration(v.playhead) + " / " + duration(v.duration))
            if not self.slider.isSliderDown():
                self.slider.setValue(round(10000 * v.playhead / max(0.01, v.duration)))
        while True:
            try:
                category, msg = self.rt.events.get_nowait()
            except Empty:
                break
            if category in ("error", "leaderboard_result", "recording_result"):
                self.notice(msg)
            elif v.mode in ("live", "qualifying"):
                self.radio.submit(category, msg)
        if v.mode in ("live", "qualifying"):
            self.radio.tick()
        else:
            self.radio.pending.clear()
        if self.toast.isVisible() and monotonic() > self.alert_until:
            self.toast.hide()

    def closeEvent(self, event):
        self.exiting = True
        self.timer.stop()
        self.stats.cancelled.set()
        self.rt.stop()
        if self.radio.engine:
            self.radio.engine.stop()
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.db.close()
        event.accept()
