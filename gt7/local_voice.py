"""Local Qt speech engines and optional loopback-only Ollama commentary."""

import http.client
import json
from time import monotonic

from PySide6.QtCore import QLocale
from PySide6.QtTextToSpeech import QTextToSpeech

from .settings import CATEGORIES


class Radio:
    def __init__(self, parent):
        self.parent = parent
        self.engine = None
        self.voices = {}
        self.message = "Голос выключен"
        self.pending = {}
        self.last = -1e9

    def prepare(self):
        if self.engine is not None:
            return
        engines = QTextToSpeech.availableEngines()
        self.message = "Локальный синтезатор речи не найден"
        for name in ("sapi", "winrt", "speechd"):
            if name not in engines:
                continue
            engine = QTextToSpeech(name, self.parent)
            for locale in engine.availableLocales():
                if locale.language() == QLocale.Language.Russian:
                    engine.setLocale(locale)
                    self.voices.update({v.name(): v for v in engine.availableVoices()})
            if self.voices:
                self.engine = engine
                self.message = "Русский голос доступен"
                return
            engine.deleteLater()
            self.message = "Установите русский голос в параметрах речи Windows"

    def configure(self, opt):
        self.options = opt
        self.pending.clear()
        if self.engine:
            self.engine.stop()
        if opt["voice"]:
            self.prepare()
            if self.voices:
                self.message = "Русский голос доступен"
                self.engine.setVoice(
                    self.voices.get(opt["voice_name"]) or next(iter(self.voices.values()))
                )
                self.engine.setVolume(opt["volume"] / 100)
        else:
            self.message = "Голос выключен"

    def submit(self, category, msg):
        if (
            self.options["voice"]
            and category in self.options["categories"]
            and category in CATEGORIES
        ):
            self.pending[category] = (monotonic(), msg)

    def tick(self):
        now = monotonic()
        self.pending = {
            k: v
            for k, v in self.pending.items()
            if now - v[0] <= max(35, self.options["interval"] * 2)
        }
        if (
            not self.voices
            or not self.pending
            or now - self.last < self.options["interval"]
            or self.engine.state() != QTextToSpeech.State.Ready
        ):
            return
        for key in ("pit", "tyres", "pace", "corners", "fuel", "consistency"):
            if key in self.pending:
                _, msg = self.pending.pop(key)
                self.engine.say(msg)
                self.last = now
                return


def local_comment(model, report):
    name = model.strip()
    if not name or "cloud" in name.lower() or "/" == name[:1]:
        raise ValueError("Укажите имя установленной локальной модели Ollama")

    def request(route, data):
        conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=90)
        try:
            conn.request(
                "POST",
                route,
                json.dumps(data).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(
                    f"Ollama вернула HTTP {response.status}. Проверьте установку модели."
                )
            return json.loads(response.read(2_000_000))
        finally:
            conn.close()

    info = request("/api/show", {"model": name})
    if info.get("remote_model") or info.get("remote_host"):
        raise ValueError("Выберите модель, которая выполняется на этом компьютере")
    result = request(
        "/api/generate",
        {
            "model": name,
            "stream": False,
            "options": {"temperature": 0.1},
            "prompt": "На русском кратко поясни отчёт гонщику. Используй только приведённые измерения. "
            "Не добавляй новых чисел, названий машин, поворотов или причин.\n" + report,
        },
    )
    answer = result.get("response", "").strip()
    if not answer:
        raise ValueError("Модель вернула пустой ответ")
    return answer
