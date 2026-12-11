"""End-to-end functional smoke test also run against the packaged Windows executable."""

import json
import math
from pathlib import Path
from struct import pack_into
from time import monotonic, sleep

from .demo import RATE, TRACK, Demo
from .engineer import Engineer
from .protocol import parse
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
    require(w.home.results.isHidden(), "Главная без записей показывает пустые показатели")
    demo = Demo(3)
    coach = Engineer(w.db, lambda *_: None)
    rec = Recorder(w.db, "live", TRACK, coach.complete_lap, coach.finish)
    for tick in range(0, math.ceil(demo.duration * RATE) + 6, 6):
        frame = demo.frame(tick)
        packet = bytearray(frame.raw)
        pack_into("<i", packet, 0x124, 24)
        rec.feed(parse(bytes(packet), frame.t))
    rec.finish()
    s = w.db.session(rec.last_sid)
    require(s["laps"] == 3 and bool(s["report"]), "Отчёт по трём кругам не записан")
    w.refresh()
    wait(lambda: w.home.overview.section is not None)
    highlighted = w.home.overview.section
    region = w.home.overview.comparison.regions[highlighted]
    require(not w.home.chart.isHidden(), "Карта заезда не отображается")
    require(len(w.home.art.highlight) >= 2, "На карте не выделен участок")
    w.home.analyse.click()
    require(w.stack.currentIndex() == 2, "Разбор не открыл анализ кругов")
    require(w.compare_page.sector.currentIndex() == highlighted, "Выбран другой участок")
    x_min, x_max = w.compare_page.graph.viewRange()[0]
    require(
        x_min <= region.start
        and x_max >= region.end
        and x_max - x_min < w.home.overview.comparison.ref.distance[-1],
        "График не приблизил нужный участок",
    )
    w.go(6)
    w.history.find.setText(TRACK)
    path = Path(w.folder) / "reference.json"
    w.db.export(s["id"], path)
    malformed = Path(w.folder) / "malformed.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["frames"][-1]["packet_base64"] = "invalid"
    malformed.write_text(json.dumps(payload), encoding="utf-8")
    try:
        w.db.import_reference(malformed)
    except ValueError:
        require(len(w.db.sessions()) == 1, "Ошибочный импорт оставил неполную запись")
    else:
        raise RuntimeError("Некорректный кадр был принят")
    w.history.load_reference(path, "Тестовый гонщик")
    wait(
        lambda: w.history.rows.rowCount() == 2 and w.history.ids() and w.history.ids()[0] != s["id"]
    )
    wait(
        lambda: w.home.overview.comparison is not None
        and w.home.overview.comparison.ref.mode == "reference"
    )
    require(w.home.delta.text() == "+0.000 с", "На главной нет разницы к загруженному эталону")
    for row_index in range(w.history.rows.rowCount()):
        for col in range(w.history.rows.columnCount()):
            w.history.rows.item(row_index, col).setSelected(True)
    w.history.compare()
    wait(lambda: w.compare_page.comp is not None)
    require(w.compare_page.details.rowCount() == 3, "Сравнение кругов не загружено")
    require(w.compare_page.comp.ref.mode == "reference", "Импортированный круг не стал эталоном")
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
