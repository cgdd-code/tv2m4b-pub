"""Album-Feld (©alb): Einstellung „Album-Feld“, Schreiben, Umstellen im Archiv, Cover-Fallback."""

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tv2m4b import cover, tagging
from tv2m4b.config import Settings, load_settings, save_settings
from tv2m4b.models import Episode
from tv2m4b.pipeline import QueueStore
from tv2m4b.tagging import album_value, topic_from_tags, update_album
from tv2m4b.webdav import RemoteFile, _parse_http_date, pending_uploads, remote_state

TOPIC = "Geschichte - Das 20. Jahrhundert"
TITLE = "Durch Mord zur absoluten Macht - Hitler dezimiert die SA (Audiodeskription)"


# -- album_value ---------------------------------------------------------------

def test_album_value_modes():
    assert album_value("titel", TOPIC, TITLE) == TITLE
    assert album_value("thema", TOPIC, TITLE) == TOPIC
    assert album_value("thema_titel", TOPIC, TITLE) == f"{TOPIC}: {TITLE}"


def test_album_value_edge_cases():
    # Titel enthält das Thema schon → kein „Tatort: Tatort: …“
    assert album_value("thema_titel", "Tatort", "Tatort: Borowski und der Schatten") == "Tatort: Borowski und der Schatten"
    # Fehlendes Thema → Titel; fehlender Titel → Thema
    assert album_value("thema", "", TITLE) == TITLE
    assert album_value("thema_titel", "", TITLE) == TITLE
    assert album_value("titel", TOPIC, "") == TOPIC
    # Unbekannter Modus verhält sich wie „titel“
    assert album_value("quatsch", TOPIC, TITLE) == TITLE


def test_topic_from_tags_prefers_grouping():
    assert topic_from_tags({"©grp": [TOPIC], "tvsh": ["x"], "©alb": [TITLE]}) == TOPIC
    assert topic_from_tags({"tvsh": [TOPIC], "©alb": [TITLE]}) == TOPIC
    assert topic_from_tags({"©grp": [""], "©alb": ["Tatort"]}) == "Tatort"  # fremde/alte Dateien
    assert topic_from_tags({}) == ""


# -- Einstellung -----------------------------------------------------------------

def test_album_field_setting_roundtrip(tmp_path: Path):
    s = Settings(base=tmp_path)
    assert s.album_field == "titel"
    s.album_field = "thema_titel"
    save_settings(s)
    assert load_settings(tmp_path).album_field == "thema_titel"
    text = s.ini_path.read_text(encoding="utf-8").replace("album_field = thema_titel", "album_field = unsinn")
    s.ini_path.write_text(text, encoding="utf-8")
    assert load_settings(tmp_path).album_field == "titel"  # ungültig → Vorgabe


# -- Schreiben und Umstellen -----------------------------------------------------------

def _group(tmp_path: Path):
    e = Episode(id="x1", channel="ARD", topic=TOPIC, title=TITLE, duration=90, timestamp=1_700_000_000)
    return QueueStore(tmp_path / "q").add_group(TITLE, [e])


@pytest.mark.parametrize("mode, expected", [
    ("titel", TITLE), ("thema", TOPIC), ("thema_titel", f"{TOPIC}: {TITLE}")])
def test_write_tags_album_mode(m4b_file: Path, tmp_path: Path, mode, expected):
    from mutagen.mp4 import MP4

    tagging.write_tags(m4b_file, _group(tmp_path), [], "", album_mode=mode)
    t = MP4(m4b_file).tags
    assert t["©alb"] == [expected] and t["©nam"] == [TITLE]
    # Das Thema bleibt unabhängig vom Modus erhalten
    assert t["©grp"] == [TOPIC] and t["tvsh"] == [TOPIC]


def test_update_album_existing_file(m4b_file: Path, tmp_path: Path):
    from mutagen.mp4 import MP4

    tagging.write_tags(m4b_file, _group(tmp_path), [], "", album_mode="thema")  # wie bis 0.2.3
    assert update_album(m4b_file, "titel") == (TOPIC, TITLE)
    t = MP4(m4b_file).tags
    assert t["©alb"] == [TITLE] and t["©grp"] == [TOPIC]
    # Zweiter Lauf ändert nichts; zurück auf „thema“ geht ebenfalls
    assert update_album(m4b_file, "titel") == (TITLE, TITLE)
    assert update_album(m4b_file, "thema") == (TITLE, TOPIC)


def test_update_album_old_file_without_grouping(m4b_file: Path):
    """Datei ohne ©grp/tvsh: Thema aus ©alb retten, bevor es überschrieben wird."""
    from mutagen.mp4 import MP4

    m = MP4(m4b_file)
    m.add_tags() if m.tags is None else None
    m.tags["©nam"], m.tags["©alb"] = ["Tatort: Alt"], ["Tatort"]
    m.save()
    update_album(m4b_file, "titel")
    t = MP4(m4b_file).tags
    assert t["©alb"] == ["Tatort: Alt"] and t["©grp"] == ["Tatort"] and t["tvsh"] == ["Tatort"]


def test_legacy_cover_reads_topic_from_grouping(m4b_file: Path, tmp_path: Path):
    """Ältere Dateien ohne Cover-Paket: Fußzeile kommt aus ©grp, nicht aus dem (jetzt Titel-)Album."""
    from mutagen.mp4 import MP4

    f = tmp_path / "alt.m4b"
    shutil.copy(m4b_file, f)
    m = MP4(f)
    m.add_tags() if m.tags is None else None
    m.tags["©nam"], m.tags["©alb"], m.tags["©grp"] = [TITLE], [TITLE], [TOPIC]
    m.save()
    pkg = cover.package_from_legacy(f)
    assert pkg.content.topic == TOPIC and pkg.content.footer == TOPIC


# -- WebDAV: geänderte Dateien erkennen ------------------------------------------------

def test_remote_state_detects_local_changes(tmp_path: Path):
    f = tmp_path / "a.m4b"
    f.write_bytes(b"x" * 100)
    uploaded = f.stat().st_mtime + 60  # Upload nach dem Erstellen
    assert remote_state(f, {}) == "fehlt"
    assert remote_state(f, {"a.m4b": RemoteFile(100, uploaded)}) == "vorhanden"
    assert remote_state(f, {"a.m4b": RemoteFile(99, uploaded)}) == "veraltet"
    assert remote_state(f, {"a.m4b": RemoteFile(100, 0.0)}) == "vorhanden"  # Server ohne Zeitangabe
    # Metadaten geändert, Größe gleich, Datei jünger als der Upload → neu hochladen
    os.utime(f, (uploaded + 3600, uploaded + 3600))
    assert remote_state(f, {"a.m4b": RemoteFile(100, uploaded)}) == "veraltet"
    assert pending_uploads([f], {"a.m4b": RemoteFile(100, uploaded)}) == [f]


def test_parse_http_date():
    ts = _parse_http_date("Sat, 14 Nov 2026 10:00:00 GMT")
    assert ts == datetime(2026, 11, 14, 10, tzinfo=timezone.utc).timestamp()
    assert _parse_http_date("") == 0.0 and _parse_http_date("kein Datum") == 0.0
