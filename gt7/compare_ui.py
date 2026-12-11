import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QListWidget, QListWidgetItem

from .analysis import CHANNELS, SECTORS, compare, laptime, load_trace, nearest_index
from .overview import recommendation
from .settings import car_name
from .widgets import (
    ACCENT,
    COLORS,
    MINT,
    Page,
    button,
    card,
    cells,
    label,
    plot,
    row,
    table,
)


def session_title(s):
    mode = (
        s["reason"]
        if s["mode"] == "reference"
        else ("Квалификация" if s["mode"] == "qualifying" else "PS5")
    )
    return f"№ {s['id']}  ·  {mode}  ·  {s['track'] or 'Без названия'}  ·  {car_name(s['car'])}"


class ComparePage(Page):
    def __init__(self, app):
        super().__init__("Анализ кругов")
        self.app = app
        self.comp = None
        self.ids = []
        self.token = 0
        self.focused_section = None
        self.distance_cursor = None
        controls, lay = card()
        self.session = QComboBox()
        self.session.currentIndexChanged.connect(self.pick_session)
        self.pick = QListWidget()
        self.pick.setMaximumHeight(110)
        self.pick.setMinimumHeight(66)
        self.pick.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        lay.addLayout(row(label("Заезд"), self.session))
        lay.addWidget(self.pick)
        self.state = label("Выберите полные круги для сравнения.", "muted", True)
        lay.addLayout(row(button("Наложить круги", self.calculate, "primary"), self.state, None))
        self.body.addWidget(controls)
        graph, lay = card()
        self.channel = QComboBox()
        for key, (name, unit) in CHANNELS.items():
            self.channel.addItem(name, key)
        self.channel.currentIndexChanged.connect(self.draw)
        lay.addLayout(row(label("Телеметрия по дистанции", "h2"), None, self.channel))
        self.graph = plot("Дистанция по эталону, м")
        self.graph.addLegend(offset=(8, 5), labelTextColor="#e5ecec")
        self.graph.setMinimumHeight(200)
        self.graph.scene().sigMouseClicked.connect(self.graph_clicked)
        self.cursor_line = pg.InfiniteLine(angle=90, pen=pg.mkPen(MINT, width=1.5))
        lay.addWidget(self.graph)
        self.cursor_readout = label(
            "Щёлкните по графику или карте, чтобы сравнить одну точку.", "mono", True
        )
        lay.addWidget(self.cursor_readout)
        self.replay_lap = QComboBox()
        self.replay_lap.currentIndexChanged.connect(self.update_replay_action)
        self.replay_point = button("Повтор с этой точки", self.preview_cursor, "quiet")
        self.replay_point.setEnabled(False)
        lay.addLayout(
            row(
                self.replay_lap, self.replay_point, button("На карту", self.open_map, "quiet"), None
            )
        )
        self.body.addWidget(graph)
        detail, lay = card("Сопоставимые участки")
        self.sector = QComboBox()
        self.sector.addItems([f"Участок {i + 1}" for i in range(SECTORS)])
        self.sector.currentIndexChanged.connect(self.select_section)
        self.best = label("Потенциальный круг —", "accent")
        lay.addLayout(row(self.sector, self.best, None))
        self.details = table(
            ["Круг", "Время", "Мин., км/ч", "Тормоз с, м", "Газ с, м", "Линия RMS, м"]
        )
        self.details.setMinimumHeight(110)
        lay.addWidget(self.details)
        self.tip = label("", "muted", True)
        lay.addWidget(self.tip)
        self.body.addWidget(detail)

    def refresh(self, sessions):
        selected = self.session.currentData()
        self.session.blockSignals(True)
        self.session.clear()
        self.session.addItem("Выберите заезд", None)
        for s in sessions:
            self.session.addItem(session_title(s), s["id"])
        index = self.session.findData(selected) if selected else (1 if sessions else 0)
        self.session.setCurrentIndex(max(0, index))
        self.session.blockSignals(False)
        valid = {s["id"] for s in sessions}
        ids = [sid for sid in self.ids if sid in valid]
        if self.comp and any(l.session not in valid for l in self.comp.laps):
            self.clear_result()
        self.set_sessions(
            ids or ([self.session.currentData()] if self.session.currentData() else []),
            preserve=True,
        )
        self.update_replay_action()

    def pick_session(self):
        sid = self.session.currentData()
        self.set_sessions([sid] if sid else [])
        self.clear_result()

    def clear_result(self):
        self.token += 1
        self.comp = None
        self.focused_section = None
        self.distance_cursor = None
        self.graph.clear()
        self.replay_lap.clear()
        self.update_replay_action()
        self.cursor_readout.setText("Щёлкните по графику или карте, чтобы сравнить одну точку.")
        self.details.setRowCount(0)
        self.best.setText("Потенциальный круг —")
        self.tip.clear()
        self.state.setText("Выберите полные круги для сравнения.")
        self.app.map_page.set_comparison(None)

    def set_sessions(self, ids, preserve=False):
        checked = {
            self.pick.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.pick.count())
            if self.pick.item(i).checkState() == Qt.CheckState.Checked
        }
        same = self.ids == ids and any(
            self.pick.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.pick.count())
        )
        self.ids = ids
        self.pick.clear()
        for sid in ids:
            s = self.app.db.session(sid)
            if not s:
                continue
            full = [l for l in self.app.db.laps(sid) if l["full"]]
            for l in full:
                key = (sid, l["id"])
                source = {"reference": "Эталон", "qualifying": "Квалификация"}.get(s["mode"], "PS5")
                text = f"{source}  ·  Заезд {sid}  ·  Круг {l['number']}     {laptime(l['ms'])}"
                item = QListWidgetItem(text)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setData(Qt.ItemDataRole.UserRole, key)
                default = (
                    l["id"] == min(full, key=lambda lap: lap["ms"])["id"]
                    if s["mode"] == "reference"
                    else l in full[-2:]
                )
                selected = key in checked if preserve and same else default
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
                self.pick.addItem(item)
        if not self.pick.count():
            self.pick.addItem("Полных кругов пока нет")

    def calculate(self):
        keys = [
            self.pick.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.pick.count())
            if self.pick.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not keys:
            self.state.setText("Отметьте хотя бы один полный круг.")
            return
        self.clear_result()
        token = self.token
        self.state.setText("Сопоставление траекторий…")

        def compute(db):
            traces = []
            for sid, lid in keys:
                s = db.session(sid)
                lap = next((l for l in db.laps(sid) if l["id"] == lid), None)
                if not lap or not s:
                    raise ValueError("Запись больше недоступна")
                traces.append(load_trace(db, s, lap))
            return compare(traces)

        def ready(result):
            if token != self.token:
                return
            self.show_comparison(result)

        self.app.job(
            compute, ready, lambda msg: self.state.setText(msg) if token == self.token else None
        )

    def show_comparison(self, result, sector=None):
        self.comp = result
        self.focused_section = sector
        self.replay_lap.clear()
        self.replay_lap.addItems([lap.label for lap in result.laps])
        self.replay_lap.setCurrentIndex(min(1, len(result.laps) - 1))
        self.update_replay_action()
        with_signals = self.sector.blockSignals(True)
        self.sector.clear()
        self.sector.addItems([section.title for section in result.regions])
        self.sector.setCurrentIndex(sector if sector is not None else 0)
        self.sector.blockSignals(with_signals)
        self.state.setText(
            f"Эталон · {result.ref.label.lower()}   /   {result.ref.distance[-1]:.0f} м"
        )
        self.draw()
        self.draw_detail()
        self.app.map_page.set_comparison(result)

    def open_result(self, result, sector=None, channel=None):
        ids = list(dict.fromkeys(lap.session for lap in result.laps))
        self.clear_result()
        blocked = self.session.blockSignals(True)
        self.session.setCurrentIndex(self.session.findData(ids[0]) if len(ids) == 1 else 0)
        self.session.blockSignals(blocked)
        self.set_sessions(ids)
        selected = {(lap.session, lap.lid) for lap in result.laps}
        for index in range(self.pick.count()):
            item = self.pick.item(index)
            key = item.data(Qt.ItemDataRole.UserRole)
            if key:
                item.setCheckState(
                    Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked
                )
        if channel:
            self.channel.setCurrentIndex(self.channel.findData(channel))
        self.app.go(2)
        self.show_comparison(result, sector)

    def open_section(self, result, sector):
        self.open_result(result, sector, channel="delta")

    def graph_clicked(self, event):
        if (
            self.comp
            and event.button() == Qt.MouseButton.LeftButton
            and self.graph.getViewBox().sceneBoundingRect().contains(event.scenePos())
        ):
            point = self.graph.getViewBox().mapSceneToView(event.scenePos())
            self.set_cursor(point.x(), seek=True)

    def set_cursor(self, distance, *, lap_index=None, seek=False):
        if self.comp is None:
            return
        if lap_index is not None:
            self.replay_lap.setCurrentIndex(lap_index)
        grid = self.comp.ref.distance
        self.distance_cursor = float(np.clip(distance, grid[0], grid[-1]))
        where = self.distance_cursor
        if self.cursor_line not in self.graph.getPlotItem().items:
            self.graph.addItem(self.cursor_line, ignoreBounds=True)
        self.cursor_line.setPos(where)
        values = [f"{where:.0f} м по эталону"]
        for lap, aligned in zip(self.comp.laps, self.comp.aligned):
            speed, brake, gas = (
                np.interp(where, grid, aligned[c]) for c in ("speed", "brake", "gas")
            )
            values.append(
                f"{lap.label}  ·  {speed:.0f} км/ч  ·  Тормоз {brake:.0f}%  ·  Газ {gas:.0f}%"
            )
        self.cursor_readout.setText("\n".join(values))
        self.update_replay_action()
        self.app.map_page.sync_cursor()
        if seek:
            target = self.cursor_target(self.replay_lap.currentIndex())
            if target:
                self.app.seek_active_replay(*target)

    def cursor_target(self, index):
        if (
            self.comp is None
            or self.distance_cursor is None
            or not 0 <= index < len(self.comp.laps)
        ):
            return None
        lap = self.comp.laps[index]
        aligned = self.comp.aligned[index]
        sample = nearest_index(self.comp.ref.distance, self.distance_cursor)
        position = float(aligned["replay_t"][sample])
        return lap.session, position

    def update_replay_action(self):
        target = self.cursor_target(self.replay_lap.currentIndex())
        session = self.app.session_cache.get(target[0]) if target else None
        self.replay_point.setEnabled(bool(session and session["closed"]))

    def preview_cursor(self, index=None):
        target = self.cursor_target(self.replay_lap.currentIndex() if index is None else index)
        if target:
            self.app.play_comparison_point(*target)

    def follow_replay(self, view):
        if self.comp is None or view.mode != "replay" or view.frame is None or view.frame.flags & 2:
            return
        for lap, aligned in zip(self.comp.laps, self.comp.aligned):
            if lap.session != view.sid or lap.number != view.frame.lap:
                continue
            timeline = aligned["replay_t"]
            distance = np.interp(view.frame.t, timeline, self.comp.ref.distance)
            if self.distance_cursor is None or abs(self.distance_cursor - distance) > 0.25:
                self.set_cursor(distance)
            return

    def select_section(self, index):
        self.focused_section = index
        self.draw_detail()
        self.zoom_section()

    def zoom_section(self):
        if self.comp is not None and self.focused_section is not None and self.focused_section >= 0:
            region = self.comp.regions[self.focused_section]
            self.graph.setXRange(region.start, region.end, padding=0.07)

    def draw(self):
        self.graph.clear()
        if not self.comp:
            return
        key = self.channel.currentData()
        title, unit = CHANNELS[key]
        self.graph.setLabel("left", f"{title}, {unit}" if unit else title)
        for i, l in enumerate(self.comp.laps):
            self.graph.plot(
                self.comp.ref.distance,
                self.comp.aligned[i][key],
                pen=pg.mkPen(COLORS[i % len(COLORS)], width=2),
                name=l.label,
            )
        self.graph.enableAutoRange()
        self.zoom_section()
        if self.distance_cursor is not None:
            self.graph.addItem(self.cursor_line, ignoreBounds=True)
            self.cursor_line.setPos(self.distance_cursor)

    def draw_detail(self):
        self.details.setRowCount(0)
        if not self.comp:
            return
        k = self.sector.currentIndex()

        def meters(v):
            return "—" if v is None else f"{v:.0f}"

        for i, l in enumerate(self.comp.laps):
            m = self.comp.sector_metrics(i, k)
            cells(
                self.details,
                i,
                [
                    l.label,
                    f"{m['time']:.3f}",
                    f"{m['minimum']:.1f}",
                    meters(m["brake"]),
                    meters(m["gas"]),
                    f"{m['line']:.2f}",
                ],
            )
        self.best.setText("Потенциальный круг  " + laptime(self.comp.potential * 1000))
        if len(self.comp.laps) > 1:
            gap = self.comp.sector_metrics(1, k)["time"] - self.comp.sector_metrics(0, k)["time"]
            title = self.comp.regions[k].title
            detail = recommendation(self.comp, k) if gap >= 0.05 else ""
            self.tip.setText(f"{title} · {gap:+.2f} с к эталону. {detail}".strip())
        else:
            self.tip.setText("Добавьте ещё один круг для оценки потерь.")

    def open_map(self):
        self.app.go(3)
        if self.comp:
            self.app.map_page.source.setCurrentIndex(1)
            section = self.comp.regions[self.sector.currentIndex()]
            distance = self.distance_cursor
            show_section = distance is None or section.start <= distance <= section.end
            self.app.map_page.sector.setCurrentIndex(
                self.sector.currentIndex() + 1 if show_section else 0
            )


class MapPage(Page):
    def __init__(self, app):
        super().__init__("Карта трассы")
        self.app = app
        self.comp = None
        self.trail = []
        self.frame = None
        self.source = QComboBox()
        self.source.addItems(["Текущий заезд", "Выбранные круги"])
        self.channel = QComboBox()
        self.channel.addItems(["Скорость", "Торможение", "Потери времени"])
        self.lap = QComboBox()
        self.sector = QComboBox()
        self.sector.addItems(["Весь круг", *(f"Участок {n + 1}" for n in range(SECTORS))])
        self.body.addLayout(row(self.source, self.channel, self.lap, self.sector, None))
        box, lay = card()
        self.graph = plot("X, м", "Z, м", aspect=True)
        self.graph.setMinimumHeight(360)
        self.graph.setMouseEnabled(x=True, y=True)
        self.graph.scene().sigMouseClicked.connect(self.clicked)
        self.legend = label("", "mono", True)
        lay.addWidget(self.graph)
        lay.addLayout(row(self.legend, None, button("Весь трек", self.reset_zoom, "quiet")))
        self.body.addWidget(box)
        self.location = label("Выберите точку на карте, чтобы прочитать измерения.", "muted", True)
        self.body.addWidget(self.location)
        self.replay_point = button(
            "Повтор с этой точки",
            lambda: app.compare_page.preview_cursor(self.lap.currentIndex()),
            "quiet",
        )
        self.replay_point.setEnabled(False)
        self.body.addLayout(row(button("К графикам", lambda: app.go(2)), self.replay_point, None))
        self.body.addStretch()
        self.coords = self.vals = self.along = None
        self.unit = ""
        self.fixed_view = False
        self.markers = None
        self.source.currentIndexChanged.connect(self.source_changed)
        self.channel.currentIndexChanged.connect(self.redraw)
        self.lap.currentIndexChanged.connect(self.redraw)
        self.sector.currentIndexChanged.connect(self.focus)
        self.graph.getViewBox().sigRangeChangedManually.connect(self.manual_range)

    def manual_range(self, *args):
        self.fixed_view = True

    def reset_zoom(self):
        self.fixed_view = False
        self.graph.autoRange()

    def source_changed(self):
        self.fixed_view = False
        self.redraw()

    def focus(self):
        self.redraw()
        if self.comp and self.source.currentIndex() == 1 and self.sector.currentIndex() > 0:
            k = self.sector.currentIndex() - 1
            region = self.comp.regions[k]
            lo, hi = region.start, region.end
            coords = self.comp.ref.xyz[
                (self.comp.ref.distance >= lo) & (self.comp.ref.distance <= hi)
            ]
            self.graph.setXRange(float(coords[:, 0].min()), float(coords[:, 0].max()), padding=0.15)
            self.graph.setYRange(float(coords[:, 2].min()), float(coords[:, 2].max()), padding=0.15)
            self.fixed_view = True
        else:
            self.reset_zoom()

    def set_comparison(self, comp):
        self.comp = comp
        self._projection = None
        self.sector.blockSignals(True)
        self.sector.clear()
        self.sector.addItem("Весь круг")
        if comp:
            self.sector.addItems([section.title for section in comp.regions])
        self.sector.blockSignals(False)
        self.lap.blockSignals(True)
        self.lap.clear()
        if comp:
            for l in comp.laps:
                self.lap.addItem(l.label)
            self.lap.setCurrentIndex(min(1, len(comp.laps) - 1))
        self.lap.blockSignals(False)
        self.redraw()

    def render(self, trail, f):
        self.trail, self.frame = trail, f
        if self.source.currentIndex() == 0:
            self.redraw()

    def redraw(self):
        self.graph.clear()
        self.markers = None
        self.replay_point.setEnabled(False)
        self.location.setText("Выберите точку на карте, чтобы прочитать измерения.")
        self.coords = self.vals = self.along = None
        historic = self.source.currentIndex() == 1
        self.lap.setEnabled(historic and self.comp is not None)
        self.sector.setEnabled(historic and self.comp is not None)
        channel = self.channel.currentIndex()
        if not historic:
            if not self.trail or channel == 2:
                self.legend.setText(
                    "Для карты потерь выберите сравнение кругов."
                    if channel == 2
                    else "Ожидание координат на трассе"
                )
                return
            a = np.asarray(self.trail)
            xy, values = a[:, :2], a[:, 2 + channel]
            distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
        else:
            if self.comp is None or self.lap.currentIndex() < 0:
                self.legend.setText(
                    "Отметьте круги в разделе «Анализ кругов» и нажмите «Наложить круги»."
                )
                return
            i = self.lap.currentIndex()
            if channel == 2 and len(self.comp.laps) < 2:
                self.legend.setText("Для карты потерь нужны два сопоставимых круга.")
                return
            chosen = self.comp.laps[i]
            # Keep each driven line in its own coordinates; transfer reference-distance channels to it.
            grid = self.comp.ref.distance
            if i:
                from .analysis import project

                guesses = np.rint(chosen.distance / chosen.distance[-1] * (len(grid) - 1)).astype(
                    int
                )
                if self._projection is None or self._projection[:2] != (
                    chosen.lid,
                    self.comp.ref.lid,
                ):
                    d, _ = project(self.comp.ref, chosen.xyz, guesses, max(12, len(grid) // 25))
                    self._projection = (chosen.lid, self.comp.ref.lid, np.maximum.accumulate(d))
                distance = self._projection[2]
            else:
                distance = grid
            xy = chosen.xyz[:, [0, 2]]
            if channel == 2:
                delta = self.comp.aligned[i]["delta"]
                # Local loss over the preceding 50 metres, not the cumulative lap delta.
                values = np.interp(distance, grid, delta) - np.interp(
                    np.maximum(0, distance - 50), grid, delta
                )
            else:
                values = chosen.values[("speed", "brake")[channel]]
            for j, l in enumerate(self.comp.laps):
                self.graph.plot(
                    l.xyz[:, 0], l.xyz[:, 2], pen=pg.mkPen(COLORS[j % len(COLORS)], width=1.8)
                )
            k = self.sector.currentIndex() - 1
            if k >= 0:
                region = self.comp.regions[k]
                keep = (distance >= region.start) & (distance <= region.end)
                xy, values, distance = xy[keep], values[keep], distance[keep]
        if not len(xy):
            return
        scale = (
            max(1, float(np.max(values)))
            if channel == 0
            else 100
            if channel == 1
            else max(0.05, float(np.max(abs(values))))
        )
        normalized = (
            np.clip(values / scale, 0, 1)
            if channel != 2
            else 0.5 + 0.5 * np.clip(values / scale, -1, 1)
        )
        cmap = pg.ColorMap([0, 0.5, 1], [QColor(MINT), QColor("#c5d6b4"), QColor(ACCENT)])
        lut = cmap.getLookupTable(nPts=48)
        step = max(1, len(xy) // 900)
        self.graph.plot(xy[:, 0], xy[:, 1], pen=pg.mkPen("#72817f", width=2.3))
        brushes = [pg.mkBrush(*c) for c in lut]
        self.graph.plot(
            xy[::step, 0],
            xy[::step, 1],
            pen=None,
            symbol="o",
            symbolSize=5,
            symbolPen=None,
            symbolBrush=[brushes[min(47, int(v * 47))] for v in normalized[::step]],
        )
        if not historic and self.frame:
            self.graph.plot(
                [self.frame.x],
                [self.frame.z],
                pen=None,
                symbol="o",
                symbolSize=12,
                symbolBrush=ACCENT,
                symbolPen=pg.mkPen("#fff", width=2),
            )
        self.coords, self.vals, self.along = xy, values, distance
        self.unit = ("км/ч", "%", "с / 50 м")[channel]
        self.legend.setText(
            f"Бирюзовый {(-scale if channel == 2 else 0):.2f}   →   Оранжевый {scale:.2f} {self.unit}"
        )
        if not self.fixed_view:
            self.graph.autoRange()
        self.sync_cursor()

    def sync_cursor(self):
        compare_page = getattr(self.app, "compare_page", None)
        if (
            compare_page is None
            or self.source.currentIndex() != 1
            or self.comp is None
            or self.coords is None
        ):
            return
        distance = compare_page.distance_cursor
        if distance is None:
            return
        grid = self.comp.ref.distance
        points = []
        for i, aligned in enumerate(self.comp.aligned):
            xyz = aligned["xyz"]
            points.append(
                dict(
                    pos=(
                        float(np.interp(distance, grid, xyz[:, 0])),
                        float(np.interp(distance, grid, xyz[:, 2])),
                    ),
                    brush=pg.mkBrush(COLORS[i % len(COLORS)]),
                )
            )
        if self.markers is None:
            self.markers = pg.ScatterPlotItem(size=11, pen=pg.mkPen("#eef2f4", width=1.5))
            self.markers.setZValue(100)
            self.graph.addItem(self.markers, ignoreBounds=True)
        self.markers.setData(spots=points)
        self.location.setText(compare_page.cursor_readout.text())
        target = compare_page.cursor_target(self.lap.currentIndex())
        session = self.app.session_cache.get(target[0]) if target else None
        self.replay_point.setEnabled(bool(session and session["closed"]))

    def clicked(self, event):
        if (
            self.coords is None
            or event.button() != Qt.MouseButton.LeftButton
            or not self.graph.getViewBox().sceneBoundingRect().contains(event.scenePos())
        ):
            return
        point = self.graph.getViewBox().mapSceneToView(event.scenePos())
        j = np.argmin(np.linalg.norm(self.coords - [point.x(), point.y()], axis=1))
        if self.source.currentIndex() == 1:
            self.app.compare_page.set_cursor(
                self.along[j], lap_index=self.lap.currentIndex(), seek=True
            )
            return
        self.location.setText(
            f"Дистанция {self.along[j]:.0f} м    ·    {self.channel.currentText()} "
            f"{self.vals[j]:.2f} {self.unit}    ·    X {self.coords[j, 0]:.1f}   Z {self.coords[j, 1]:.1f}"
        )
        self.graph.plot(
            [self.coords[j, 0]],
            [self.coords[j, 1]],
            pen=None,
            symbol="+",
            symbolSize=15,
            symbolPen=pg.mkPen("#fff", width=2),
        )
