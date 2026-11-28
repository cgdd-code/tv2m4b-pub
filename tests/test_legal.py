"""Willkommensdialog, Über-Dialog, Projekt-Link, Lizenz und Haftungsausschluss (seit 0.3.1)."""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_welcome_defaults_documents(qapp, tmp_path: Path):
    """Vorschlag: ~/Documents/tv2m4b/…; „Überspringen“ übernimmt die Vorschläge."""
    from tv2m4b.config import Settings
    from tv2m4b.gui.welcome_dialog import DEFAULT_DIRS, WelcomeDialog

    dlg = WelcomeDialog(Settings(base=tmp_path), translocated=False, icloud=False)
    assert not dlg.translocation_band.isVisibleTo(dlg)
    assert dlg.skip_btn.isVisibleTo(dlg) and not dlg.back_btn.isEnabled()
    dlg.skip()
    s = dlg.result_settings()
    assert (s.archive_dir, s.work_dir, s.log_dir) == tuple(DEFAULT_DIRS.values())
    assert s.archive_path == Path.home() / "Documents" / "tv2m4b" / "archiv"
    assert dlg.skipped


def test_welcome_steps_and_own_folders(qapp, tmp_path: Path):
    from tv2m4b.config import Settings
    from tv2m4b.gui.welcome_dialog import WelcomeDialog

    dlg = WelcomeDialog(Settings(base=tmp_path), translocated=True, icloud=False)
    assert dlg.translocation_band.isVisibleTo(dlg)  # Hinweis „App erst verschieben“
    dlg.next_btn.click()
    assert dlg.pages.currentIndex() == 1 and dlg.back_btn.isEnabled()
    dlg.archive.edit.setText(str(tmp_path / "hoerbuecher"))
    dlg.next_btn.click()
    assert dlg.pages.currentIndex() == 2 and dlg.next_btn.text().startswith("Fertig")
    assert not dlg.skip_btn.isVisibleTo(dlg)
    dlg.next_btn.click()  # Fertig
    assert dlg.result() == dlg.DialogCode.Accepted and not dlg.skipped
    assert dlg.result_settings().archive_path == tmp_path / "hoerbuecher"
    # leeres Feld → Vorschlag statt ungültigem Ordner
    dlg.work.edit.setText("")
    assert dlg.result_settings().work_dir.endswith("tv2m4b/arbeit")


def test_first_start_dialog_only_without_ini(qapp, tmp_path: Path, monkeypatch):
    """App-Start: ohne INI → Willkommensdialog und INI mit den gewählten Ordnern; mit INI → kein Dialog."""
    from tv2m4b.config import load_settings, save_settings
    from tv2m4b.gui import welcome_dialog

    shown = []
    monkeypatch.setattr(welcome_dialog, "documents_in_icloud", lambda: False)
    monkeypatch.setattr(welcome_dialog.WelcomeDialog, "exec", lambda self: shown.append(1) or 1)
    s = load_settings(tmp_path)
    assert not s.ini_path.exists()
    s = welcome_dialog.run_first_start(s)
    save_settings(s)
    assert shown == [1] and "~/Documents/tv2m4b/archiv" in s.ini_path.read_text(encoding="utf-8")
    assert load_settings(tmp_path).archive_dir == "~/Documents/tv2m4b/archiv"


def test_welcome_icloud_documents(qapp, tmp_path: Path, monkeypatch):
    """„Dokumente“ in iCloud → Vorschlag Musik + Library, mit Erklärung (seit 0.3.2)."""
    from tv2m4b import app_paths
    from tv2m4b.config import Settings
    from tv2m4b.gui.welcome_dialog import ICLOUD_DIRS, WelcomeDialog, default_dirs

    dlg = WelcomeDialog(Settings(base=tmp_path), translocated=False, icloud=True)
    dlg.go(1)
    assert dlg.archive.value() == "~/Music/tv2m4b" and "Library" in dlg.work.value()
    texts = " ".join(lbl.text() for lbl in dlg.findChildren(type(dlg.step_label)))
    assert "iCloud" in texts
    s = dlg.result_settings()
    assert s.archive_path == Path.home() / "Music" / "tv2m4b"
    assert s.log_path == Path.home() / "Library" / "Logs" / "tv2m4b"
    assert default_dirs(True) == ICLOUD_DIRS
    # Erkennung: Ordner „iCloud Drive/Documents“ bzw. Finder-Einstellung
    monkeypatch.setattr(app_paths.Path, "home", staticmethod(lambda: tmp_path))
    (tmp_path / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "Documents").mkdir(parents=True)
    assert app_paths.documents_in_icloud()


def test_documents_in_icloud_via_finder_setting(tmp_path: Path, monkeypatch):
    import subprocess

    from tv2m4b import app_paths

    monkeypatch.setattr(app_paths.Path, "home", staticmethod(lambda: tmp_path))
    answers = {"out": "1\n", "rc": 0}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, answers["rc"],
                                                                                      answers["out"], ""))
    assert app_paths.documents_in_icloud()
    answers.update(out="0\n")
    assert not app_paths.documents_in_icloud()
    answers.update(rc=1, out="")  # Schlüssel nicht gesetzt
    assert not app_paths.documents_in_icloud()


def test_about_dialog_texts_and_diagnostics(qapp, tmp_path: Path):
    from tv2m4b import __version__, legal
    from tv2m4b.config import Settings
    from tv2m4b.gui.about_dialog import AboutDialog, diagnostics

    log = tmp_path / "tv2m4b.log"
    log.write_text("\n".join(f"Zeile {i}" for i in range(200)), encoding="utf-8")
    dlg = AboutDialog(None, Settings(base=tmp_path), log)
    assert [dlg.tabs.tabText(i) for i in range(3)] == ["Über", "Lizenzen", "Haftungsausschluss"]
    assert legal.PROJECT_URL in dlg.link_label.text()
    texts = [dlg.tabs.widget(i).toPlainText() for i in range(3)]
    assert "Vibe-Coding" in texts[0]
    assert "MIT-Lizenz" in texts[1] and "mutagen" in texts[1] and "GPL-2.0-or-later" in texts[1]
    assert "ohne jede Gewährleistung" in texts[2] and "privaten Gebrauch" in texts[2]
    diag = dlg.copy_diagnostics()
    assert diag.startswith(f"tv2m4b {__version__}") and "Zeile 199" in diag and "Zeile 100" not in diag
    assert QApplication.clipboard().text() == diag and "Zwischenablage" in dlg.copied_label.text()
    assert "afconvert:" in diagnostics()


def test_settings_page_links_project_and_about(qapp, tmp_path: Path, monkeypatch):
    from tv2m4b import legal
    from tv2m4b.config import Settings
    from tv2m4b.gui import main_window

    monkeypatch.setattr(main_window.MainWindow, "_check_tools", lambda self: None)
    win = main_window.MainWindow(Settings(base=tmp_path))
    assert legal.PROJECT_URL in win.settings_tab.project_link.text()
    opened = []
    monkeypatch.setattr(win, "_about", lambda: opened.append(1))
    win.settings_tab.about_requested.disconnect()
    win.settings_tab.about_requested.connect(win._about)
    win.settings_tab.about_requested.emit()
    assert opened == [1]
    win.close()


def test_license_and_texts_in_repository():
    """LICENSE (MIT), README mit Vibecode-Hinweis, Haftungsausschluss, Screenshots und Installation."""
    from tv2m4b import legal

    lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert lic.startswith("MIT License") and "mutagen" in lic
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for paragraph in legal.DISCLAIMER:  # wortgleich wie im Programm
        assert paragraph in readme
    assert legal.VIBECODE in readme and "## Installation" in readme
    assert legal.PRIVACY in readme and "SECURITY.md" in readme and (ROOT / "SECURITY.md").exists()  # 0.3.3
    for shot in ("suche", "warteliste", "cover-editor"):
        assert f"docs/screenshots/{shot}.png" in readme
        assert (ROOT / "docs" / "screenshots" / f"{shot}.png").exists()
    manual = (ROOT / "docs" / "BENUTZERHANDBUCH.md").read_text(encoding="utf-8")
    assert legal.DISCLAIMER[0] in manual and "Willkommen" in manual and legal.PRIVACY in manual
    assert (ROOT / ".github" / "ISSUE_TEMPLATE" / "fehlerbericht.yml").exists()
