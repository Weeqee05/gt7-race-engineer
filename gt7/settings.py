import json
import os
import tempfile
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from .demo import DEMO_CAR, DEMO_NAME

ASSETS = Path(__file__).resolve().parent / "assets"
CATEGORIES = {
    "pace": "Результат круга",
    "fuel": "Запас топлива",
    "pit": "Пит-стоп",
    "corners": "Точки потерь",
    "consistency": "Стабильность",
    "tyres": "Температура шин",
}
DEFAULT = dict(
    host="",
    fmt="C",
    track="",
    data_dir="",
    voice=False,
    voice_name="",
    volume=75,
    interval=20,
    categories=list(CATEGORIES),
    tyre_limit=0,
    model="",
    scale=100,
    demo_rate=4,
    monitor=0,
)


def base_dir():
    if os.environ.get("GT7_DATA_HOME"):
        return Path(os.environ["GT7_DATA_HOME"]).expanduser()
    return (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "GT7 Race Engineer"
    )


class Settings:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else base_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "settings.json"
        self.values = deepcopy(DEFAULT)
        if self.path.exists():
            try:
                values = json.loads(self.path.read_text(encoding="utf8"))
                self.values.update(
                    {
                        k: v
                        for k, v in values.items()
                        if k in DEFAULT and type(v) is type(DEFAULT[k])
                    }
                )
            except (ValueError, OSError, AttributeError):
                pass

    @property
    def folder(self):
        return Path(self.values["data_dir"]) if self.values["data_dir"] else self.root

    def save(self, **values):
        new = {**self.values, **values}
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", dir=self.root, delete=False, encoding="utf-8"
        ) as f:
            json.dump(new, f, ensure_ascii=False, indent=2)
        try:
            os.replace(f.name, self.path)
        finally:
            Path(f.name).unlink(missing_ok=True)
        self.values = new


@lru_cache(1)
def catalog():
    return json.loads((ASSETS / "cars.json").read_text(encoding="utf-8"))


def car_name(number):
    if number == DEMO_CAR:
        return DEMO_NAME
    return catalog().get(str(number), f"Автомобиль № {number}")
