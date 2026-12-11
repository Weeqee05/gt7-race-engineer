import argparse
import logging
import os
import sys
from logging.handlers import RotatingFileHandler


def main(argv=None):
    parser = argparse.ArgumentParser(description="GT7 Race Engineer")
    parser.add_argument("--demo", action="store_true", help="Запустить демонстрационный заезд")
    parser.add_argument("--self-test", action="store_true", help="Проверить установленную сборку")
    args = parser.parse_args(argv)
    import tempfile

    temp = tempfile.TemporaryDirectory() if args.self_test else None
    if temp:
        os.environ["GT7_DATA_HOME"] = temp.name
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from .settings import Settings

    config = Settings()
    if config.values["scale"] != 100:
        os.environ["QT_SCALE_FACTOR"] = str(config.values["scale"] / 100)
    from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, QTranslator
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .storage import Archive
    from .widgets import theme
    from .window import Window

    app = QApplication([sys.argv[0]])
    app.setApplicationName("GT7 Race Engineer")
    QLocale.setDefault(QLocale(QLocale.Language.Russian))
    translator = QTranslator(app)
    translator.load("qtbase_ru", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    app.installTranslator(translator)
    theme(app)
    try:
        config.folder.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(config.folder / "gt7.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise RuntimeError(
                "Эта папка уже открыта другим экземпляром приложения или недоступна для записи."
            )
        logger = logging.getLogger()
        logger.setLevel(logging.INFO)
        handler = RotatingFileHandler(
            config.folder / "engineer.log", maxBytes=768000, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
        db = Archive(config.folder)
        db.recover()
        window = Window(config, db)
        window.show()
        if config.values["monitor"]:
            window.move_screen(config.values["monitor"])
        if args.self_test:
            from .selftest import exercise

            try:
                exercise(app, window)
            finally:
                window.close()
            code = 0
        else:
            if args.demo:
                window.capture("demo")
            code = app.exec()
        handler.close()
        logger.removeHandler(handler)
        lock.unlock()
        return code
    except Exception as exc:
        logging.exception("Ошибка запуска")
        if args.self_test:
            raise
        QMessageBox.critical(None, "Ошибка GT7 Race Engineer", str(exc))
        return 1
    finally:
        if temp:
            temp.cleanup()


if __name__ == "__main__":
    sys.exit(main())
