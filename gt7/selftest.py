"""End-to-end functional smoke test also run against the packaged Windows executable."""

import math
from pathlib import Path
from time import monotonic, sleep

from .demo import RATE, TRACK, Demo
from .engineer import Engineer
from .recording import Recorder


def exercise(qapp, w):
    def require(condition, msg):
        if not condition:
            raise RuntimeError(msg)

    def wait(check, timeout=7):
        end = monotonic() + timeout
        while monotonic() < end:
            qapp.processEvents()
            if check():
                return
            sleep(0.015)
        raise RuntimeError("Истекло время проверки интерфейса")

    require(not w.db.sessions(), "Для самопроверки нужна временная база")
    w.home.head.itemAt(w.home.head.count() - 2).widget().click()
    wait(lambda: w.rt.state()[0].frame is not None)
    w.stop_btn.click()
    require(w.db.sessions()[0]["closed"], "Остановка не сохранила демо-заезд")
    demo = Demo(3)
    coach = Engineer(w.db, lambda *_: None)
    rec = Recorder(w.db, "demo", TRACK, coach.complete_lap, coach.finish)
    for tick in range(0, math.ceil(demo.duration * RATE) + 6, 6):
        rec.feed(demo.frame(tick))
    rec.finish()
    s = w.db.session(rec.last_sid)
    require(s["laps"] == 3 and bool(s["report"]), "Отчёт по трём кругам не записан")
    w.refresh()
    w.go(6)
    w.history.find.setText(TRACK)
    w.history.rows.selectRow(0)
    w.history.compare()
    wait(lambda: w.compare_page.comp is not None)
    require(w.compare_page.details.rowCount() == 2, "Сравнение кругов не загружено")
    w.compare_page.open_map()
    w.map_page.channel.setCurrentIndex(2)
    w.map_page.sector.setCurrentIndex(2)
    require(w.map_page.coords is not None and len(w.map_page.coords) > 10, "Карта потерь пуста")
    w.go(4)
    w.strategy.session.setCurrentIndex(w.strategy.session.findData(s["id"]))
    w.strategy.take()
    wait(lambda: w.strategy.tank.value() == 65 and w.strategy.lap.value() > 1)
    require(w.strategy.remaining.value() == 0, "Завершённый заезд получил лишнюю дистанцию")
    w.strategy.remaining.setValue(5)
    require(w.strategy.result.rowCount() >= 8, "Не построен прогноз топлива")
    w.go(5)
    w.engineer.session.setCurrentIndex(w.engineer.session.findData(s["id"]))
    require("Стабильность" in w.engineer.report.toPlainText(), "Разбор заезда недоступен")
    dest = Path(w.folder) / "check.csv"
    w.db.export(s["id"], dest)
    require(dest.stat().st_size > 10000, "Экспорт CSV не содержит кадров")
    w.play(s)
    w.rt.replay.control(paused=True, position=10)
    wait(lambda: w.rt.state()[0].paused and abs(w.rt.state()[0].playhead - 10) < 0.1)
    w.stop()
    for i in range(9):
        w.go(i)
        w.tick()
        qapp.processEvents()
    require(len(w.db.sessions()) == 2, "Повтор создал лишнюю сессию")
