from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QLineEdit,
)

from .network import lan_ip
from .settings import CATEGORIES
from .strategy_ui import spin
from .widgets import Page, button, card, label, row


class SettingsPage(Page):
    def __init__(self, app):
        super().__init__("Настройки")
        self.app = app
        opt = app.cfg.values
        self.head.addWidget(button("Сохранить настройки", self.save, "primary"))
        net, layout = card("Подключение к PlayStation")
        fields = QFormLayout()
        self.host = QLineEdit(opt["host"])
        self.host.setPlaceholderText("Автопоиск в локальной сети")
        self.track = QLineEdit(opt["track"])
        self.track.setPlaceholderText("Введите название вручную")
        self.fmt = QComboBox()
        self.fmt.addItems(["C", "A", "B", "~"])
        self.fmt.setCurrentText(opt["fmt"])
        fields.addRow("IP-адрес PS5", self.host)
        fields.addRow("Формат пакета", self.fmt)
        fields.addRow("Трасса", self.track)
        layout.addLayout(fields)
        layout.addWidget(
            label(
                "PS5 и ПК должны находиться в одной локальной сети. Запустите заезд в GT7.",
                "small",
                True,
            )
        )
        layout.addLayout(row(button("Подключить PS5", self.connect), None))
        self.body.addWidget(net)
        sound, layout = card("Голосовой инженер")
        fields = QFormLayout()
        self.enabled = QCheckBox("Озвучивать сообщения по-русски")
        self.enabled.setChecked(opt["voice"])
        self.voice = QComboBox()
        self.voice.addItem(opt["voice_name"] or "Системный русский голос", opt["voice_name"])
        self.volume = spin(0, 100, opt["volume"], " %")
        self.cool = spin(3, 180, opt["interval"], " с")
        self.tyre = spin(0, 200, opt["tyre_limit"], " °C")
        self.tyre.setSpecialValueText("Отключён")
        layout.addWidget(self.enabled)
        fields.addRow("Голос Windows", self.voice)
        fields.addRow("Громкость", self.volume)
        fields.addRow("Минимальный интервал", self.cool)
        fields.addRow("Свой порог температуры шины", self.tyre)
        layout.addLayout(fields)
        self.enabled.toggled.connect(self.voices)
        self.categories = {}
        grid = QGridLayout()
        for i, (key, name) in enumerate(CATEGORIES.items()):
            check = QCheckBox(name)
            check.setChecked(key in opt["categories"])
            self.categories[key] = check
            grid.addWidget(check, i // 3, i % 3)
        layout.addLayout(grid)
        self.voice_status = label(app.radio.message, "small", True)
        layout.addWidget(self.voice_status)
        self.body.addWidget(sound)
        self.voices(self.enabled.isChecked())
        extra, layout = card("Данные и рабочее место")
        self.dir = QLineEdit(opt["data_dir"] or str(app.cfg.root))
        self.dir.setReadOnly(True)
        self.model = QLineEdit(opt["model"])
        self.model.setPlaceholderText("Имя локальной модели Ollama · необязательно")
        self.demo = QComboBox()
        for n in (1, 2, 4, 8, 16):
            self.demo.addItem(f"×{n}", n)
        self.demo.setCurrentIndex(max(0, self.demo.findData(opt["demo_rate"])))
        self.scale = spin(75, 200, opt["scale"], " %")
        self.screen = QComboBox()
        for i, s in enumerate(QApplication.screens()):
            self.screen.addItem(
                f"Экран {i + 1}  ·  {s.name()}  ·  {s.size().width()} × {s.size().height()}", i
            )
        self.screen.setCurrentIndex(min(opt["monitor"], self.screen.count() - 1))
        fields = QFormLayout()
        fields.addRow("Папка телеметрии", row(self.dir, button("Выбрать…", self.directory)))
        fields.addRow("Скорость демонстрации", self.demo)
        fields.addRow("Модель Ollama", self.model)
        fields.addRow("Масштаб интерфейса", self.scale)
        fields.addRow(
            "Монитор",
            row(
                self.screen,
                button("Перенести окно", lambda: app.move_screen(self.screen.currentIndex())),
            ),
        )
        layout.addLayout(fields)
        layout.addWidget(
            label(
                "Новая папка и масштаб применятся при следующем запуске. В выбранной папке откроется её собственная история.",
                "small",
                True,
            )
        )
        self.body.addWidget(extra)
        self.result = label("", "accent", True)
        self.body.addWidget(self.result)

    def voices(self, on):
        if on:
            wanted = self.voice.currentData()
            self.app.radio.prepare()
            self.voice.clear()
            self.voice.addItem("Системный русский голос", "")
            for name in self.app.radio.voices:
                self.voice.addItem(name, name)
            self.voice.setCurrentIndex(max(0, self.voice.findData(wanted)))
            self.voice_status.setText(self.app.radio.message)

    def directory(self):
        path = QFileDialog.getExistingDirectory(self, "Папка телеметрии", self.dir.text())
        if path:
            self.dir.setText(path)

    def save(self):
        try:
            host = lan_ip(self.host.text())
        except ValueError:
            self.result.setText("Введите локальный IPv4-адрес PS5 или оставьте поле пустым.")
            self.app.notice(self.result.text())
            return False
        self.app.cfg.save(
            host=host,
            track=self.track.text().strip()[:100],
            fmt=self.fmt.currentText(),
            interval=self.cool.value(),
            volume=self.volume.value(),
            voice=self.enabled.isChecked(),
            voice_name=self.voice.currentData() or "",
            categories=[k for k, v in self.categories.items() if v.isChecked()],
            data_dir=self.dir.text(),
            scale=self.scale.value(),
            model=self.model.text().strip(),
            demo_rate=self.demo.currentData(),
            monitor=self.screen.currentIndex(),
            tyre_limit=self.tyre.value(),
        )
        self.app.radio.configure(self.app.cfg.values)
        self.voice_status.setText(self.app.radio.message)
        self.app.engineer.draw()
        self.result.setText("Настройки сохранены")
        self.app.notice("Настройки сохранены")
        return True

    def connect(self):
        if self.save():
            self.app.capture("live")
