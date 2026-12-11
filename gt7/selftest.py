"""End-to-end functional smoke test also run against the packaged Windows executable."""

import json
import math
from dataclasses import replace
from pathlib import Path
from struct import pack_into
from time import monotonic, sleep
from types import SimpleNamespace

from PySide6.QtCore import QPointF, Qt

from .demo import RATE, TRACK, Demo
from .engineer import Engineer
from .network import Diagnostics
from .protocol import parse
from .recording import Recorder
from .runtime import View
from .window import PAGES, QUALIFICATION_PAGE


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
    # Pin a slower imported lap; the user's faster lap must stay a separate result.
    imported = next(row for row in w.db.sessions() if row["mode"] == "reference")
    pinned = max(
        (lap for lap in w.db.laps(imported["id"]) if lap["full"]), key=lambda lap: lap["ms"]
    )
    w.history.pin_lap(imported["id"], pinned["id"])
    wait(lambda: w.home.overview.has_pin)
    require(
        w.home.overview.comparison.ref.lid == pinned["id"], "Главная подменила закреплённый круг"
    )
    require(w.home.delta.text().startswith("-"), "Более быстрый личный круг не показал выигрыш")
    w.go(6)
    w.history.rows.clearSelection()
    own_row = next(
        i
        for i in range(w.history.rows.rowCount())
        if w.history.rows.item(i, 0).data(Qt.ItemDataRole.UserRole) == s["id"]
    )
    w.history.rows.selectRow(own_row)
    require(w.history.compare_pin_action.isEnabled(), "История не нашла эталон заезда")
    w.history.compare_pin_action.click()
    wait(lambda: w.compare_page.comp is not None)
    comparison = w.compare_page.comp
    require(
        comparison.ref.lid == pinned["id"] and len(comparison.laps) == 2,
        "Сравнение не сохранило закреплённый круг",
    )
    w.compare_page.open_map()
    w.map_page.sector.setCurrentIndex(0)
    qapp.processEvents()
    index = len(w.map_page.coords) // 2
    xy = w.map_page.coords[index]
    point = w.map_page.graph.getViewBox().mapViewToScene(QPointF(*xy))
    w.map_page.clicked(
        SimpleNamespace(button=lambda: Qt.MouseButton.LeftButton, scenePos=lambda: point)
    )
    distance = w.compare_page.distance_cursor
    require(
        distance is not None and abs(distance - w.map_page.along[index]) < 0.1,
        "Щелчок по карте не перенёс курсор графика",
    )
    require(len(w.map_page.markers.points()) == 2, "Карта не отметила оба круга")
    require("Тормоз" in w.compare_page.cursor_readout.text(), "Курсор не показал значения педалей")
    sid, position = w.compare_page.cursor_target(w.map_page.lap.currentIndex())
    require(sid == s["id"] and position > 1, "Не найдена временная метка в записи пилота")
    w.map_page.replay_point.click()
    wait(lambda: w.rt.state()[0].paused and abs(w.rt.state()[0].playhead - position) < 0.05)
    require(w.stack.currentIndex() == 3, "Просмотр точки переключил страницу карты")
    w.stop()
    w.go(7)
    wait(lambda: w.stats.progress is not None)
    require(w.stats.runs.rowCount() == 1, "Прогресс включил чужой заезд")
    require(w.stats.runs.item(0, 5).text().startswith("-"), "Прогресс не показал выигрыш к эталону")

    w.toggle_driving()
    low_fuel = demo.frame(500)
    low_fuel = replace(low_fuel, fuel=0.1, rpm=9000, tyres=(140, 140, 140, 140))
    live = View(
        mode="live",
        status="Приём телеметрии",
        frame=low_fuel,
        elapsed=12.345,
        delta=0.321,
        pinned_delta=True,
    )
    w.live.render(live, Diagnostics(host="127.0.0.1"), [], None)
    panel = w.live.driving_display
    require(
        w.live.full_display.isHidden() and not panel.isHidden(),
        "Приборы остались в компактном режиме",
    )
    require(
        panel.timer_value.text() == "0:12.345" and panel.delta_value.text() == "+0.321 с",
        "Компактный режим не показал время и разницу",
    )
    require(panel.alert.text() == "В баке меньше 6 % топлива", "Неверный приоритет предупреждения")
    panel.render(replace(live, status="Связь потеряна"), Diagnostics(), 95)
    require(
        panel.alert.text() == "Связь потеряна" and panel.timer_value.text() == "—",
        "Экран показывает устаревшую телеметрию при потере связи",
    )
    w.toggle_driving()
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
    w.go(6)
    w.history.rows.clearSelection()
    w.history.rows.selectRow(own_row)
    w.rt.update(mode="qualifying")
    w.history.replay()
    require(
        w.rt.state()[0].mode == "qualifying"
        and w.rt.replay is None
        and "Остановите запись PS5" in w.toast.text(),
        "Повтор из истории прервал запись квалификации",
    )
    w.rt.update(mode="idle")
    w.play(s)
    w.rt.replay.control(paused=True, position=10)
    wait(lambda: w.rt.state()[0].paused and abs(w.rt.state()[0].playhead - 10) < 0.1)
    w.stop()
    w.open_qualification()
    require(w.stack.currentIndex() == QUALIFICATION_PAGE, "Раздел квалификации не открылся")
    q = w.qualification
    q.slot.setCurrentText("B")
    q.track.setText(TRACK)
    q.official.setText("1:30.500")
    q.save.click()
    require(q.best.value.text() == "1:30.500", "Ручной результат гонки B не отображается")
    q.slot.setCurrentText("A")
    require(q.best.value.text() == "—", "Результат гонки B появился в гонке A")
    q.slot.setCurrentText("B")
    require(q.best.value.text() == "1:30.500", "Результат гонки B потерян при смене события")
    qualifier = replace(live, mode="qualifying", qualifier=True, qualifying_ms=90500)
    w.live.render(qualifier, Diagnostics(host="127.0.0.1"), [], None)
    require(
        w.live.fuel.isHidden()
        and not w.live.week_best.isHidden()
        and w.live.week_best.value.text() == "1:30.500"
        and "баку" not in w.live.warning.text()
        and "шин" not in w.live.warning.text(),
        "Приборы квалификации показывают неверные показатели",
    )
    require(w.live.wheels.item(0, 1).text() == "140.0", "Не показана температура шины")
    panel.render(qualifier, Diagnostics(host="127.0.0.1"), 95)
    require(panel.alert.text() == "Переключите передачу", "Неверное предупреждение в квалификации")
    for i in range(len(PAGES)):
        w.go(i)
        w.tick()
        qapp.processEvents()
    require(len(w.db.sessions()) == 2, "Повтор создал лишнюю сессию")
