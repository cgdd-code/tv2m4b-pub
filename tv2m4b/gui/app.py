"""Programmstart der GUI."""

from __future__ import annotations

import logging
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, __version__
from ..app_paths import base_dir, is_frozen, resource_path
from ..config import load_settings, save_settings
from ..logging_setup import setup_logging


def dns_selftest() -> int:
    """``tv2m4b --dns-test``: Namensauflösung über System, Cloudflare und Quad9 prüfen (ohne GUI)."""
    from .. import dns

    ok = True
    for provider in ("system", "cloudflare", "quad9"):
        try:
            print("OK    " + dns.test_provider(provider))
        except Exception as e:  # pragma: no cover - abhängig vom Netz
            ok = False
            print(f"FEHLER {provider}: {e}")
    return 0 if ok else 1


def install_exception_logging() -> None:
    """Unerwartete Python-Fehler mit Aufrufstapel ins Protokoll schreiben (seit 0.2.16).

    Ein Fehler in einem Qt-Slot (z. B. Knopfdruck) beendet das Programm nicht, sondern
    bricht nur die Aktion ab – PySide gibt ihn über ``sys.excepthook`` auf stderr aus. In der
    gebündelten App sieht stderr niemand; der Fehler blieb spurlos (Anlass: Metadaten-Dialog
    meldete nach dem Speichern weiter „nicht gespeichert“). Gleiches für Hintergrund-Threads.
    """
    import threading

    log = logging.getLogger("tv2m4b.fehler")
    previous = sys.excepthook

    def hook(exc_type, exc, tb):
        log.error("Unerwarteter Fehler", exc_info=(exc_type, exc, tb))
        previous(exc_type, exc, tb)

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            log.error("Unerwarteter Fehler im Thread %s", getattr(args.thread, "name", "?"),
                      exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = hook
    threading.excepthook = thread_hook


def main() -> int:
    if "--dns-test" in sys.argv:
        return dns_selftest()
    settings = load_settings(base_dir())
    # QApplication früh anlegen: Beim ersten Start (keine INI) fragt der Willkommensdialog
    # nach den Ordnern – noch bevor Protokoll- und Arbeitsordner angelegt werden.
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    from .theme import apply_theme
    from .widgets import install_german_translation

    translated = install_german_translation(app)  # Kontextmenüs „Kopieren“ statt „Copy“
    apply_theme(app)  # Farben, Knöpfe, Karten, Seitenleiste (theme.py), folgt Hell/Dunkel
    icon = resource_path("tv2m4b.icns")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    first_start = not settings.ini_path.exists()
    if first_start:
        from .welcome_dialog import run_first_start

        settings = run_first_start(settings)
    settings.ensure_dirs()
    if first_start:
        save_settings(settings)  # INI mit den gewählten Ordnern anlegen (sichtbar und editierbar)
    log_file = setup_logging(settings.log_path)
    # Bei harten Abstürzen (z. B. Speicherzugriffsfehler in Qt) den Python-
    # Aufrufstapel aller Threads in eine eigene Datei schreiben – der macOS-
    # Absturzbericht zeigt nur die C++-Seite.
    import faulthandler

    _crash_file = open(settings.log_path / "absturz.log", "a", encoding="utf-8")  # bleibt offen bis Programmende
    faulthandler.enable(_crash_file, all_threads=True)
    log = logging.getLogger("tv2m4b")
    install_exception_logging()
    log.info("Start %s %s (gebündelt: %s), Basis: %s, Log: %s", APP_NAME, __version__, is_frozen(), settings.base, log_file)
    from .. import dns
    from ..app_paths import find_tool

    dns.install(settings.dns_mode)  # Namensauflösung (System / Cloudflare / Quad9)

    for tool in ("ffmpeg", "ffprobe", "afconvert"):
        log.info("Werkzeug %s: %s", tool, find_tool(tool) or "NICHT GEFUNDEN")

    if not translated:
        log.warning("Deutsche Qt-Übersetzung (qtbase_de.qm) nicht gefunden – Qt-Texte bleiben englisch")
    if first_start:
        log.info("Erster Start: Ordner %s, %s, %s", settings.archive_dir, settings.work_dir, settings.log_dir)

    from .main_window import MainWindow  # erst nach QApplication importieren

    win = MainWindow(settings)
    win.show()
    return app.exec()
