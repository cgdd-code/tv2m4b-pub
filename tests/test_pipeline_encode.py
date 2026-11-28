"""Integrationstest: Aus vorbereiteten Zwischendateien entsteht ein vollständiges Hörbuch.

Der Test nutzt afconvert (macOS) statt ffmpeg, damit er ohne die gebündelten
ffmpeg-Binärdateien läuft: Die Folge ist bereits „aufbereitet“ (Zustand READY).
"""

import io
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from tv2m4b.config import Settings
from tv2m4b.models import ChapterMark, Episode, EpisodeState
from tv2m4b.mp4chapters import read_chapters
from tv2m4b.pipeline import Pipeline, QueueStore
from tv2m4b.tagging import read_metadata, read_mvw_ids


def _jpeg(color, size=(1000, 1000)):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "JPEG")
    return b.getvalue()


@pytest.mark.skipif(not shutil.which("afconvert"), reason="nur macOS")
def test_encode_group(tmp_path: Path, m4b_file: Path):
    s = Settings(base=tmp_path)
    s.ensure_dirs()
    store = QueueStore(s.work_path)
    e = Episode(id="abc=", channel="BR", topic="Tatort", title="Tatort: Die Welle (Hörfassung)",
                description="Beschreibung der Folge.", timestamp=1784657700, duration=90,
                url_website="https://www.ardmediathek.de/video/x")
    g = store.add_group(e.title, [e])
    j = g.jobs[0]
    d = store.job_dir(j)
    # Zwischendateien wie nach _process_episode
    subprocess.run(["afconvert", str(m4b_file), "-o", str(d / "audio.flac"), "-f", "flac", "-d", "flac"], check=True)
    (d / "web_1.img").write_bytes(_jpeg("orange", (1920, 1080)))
    (d / "chapter_000.jpg").write_bytes(_jpeg("red"))
    (d / "chapter_001.jpg").write_bytes(_jpeg("blue"))
    j.audio_file, j.audio_duration, j.web_images = "audio.flac", 90.0, ["web_1.img"]
    j.chapters = [ChapterMark(0, "Die Welle (Hörfassung)", "chapter_000.jpg"),
                  ChapterMark(45, "Zweiter Teil beginnt.", "chapter_001.jpg")]
    j.transcript = "Hallo.\nWelt."
    j.state = EpisodeState.READY

    events = []
    p = Pipeline(store, lambda: s, events.append)
    p._encode_group(g)

    out = Path(g.output_file)
    assert out.exists() and out.parent == s.archive_path
    assert out.name.startswith("Tatort_Die-Welle-(Hörfassung)_") and out.name.endswith("_tv2m4b.m4b")
    md = read_metadata(out)
    tags = dict(md.tags)
    assert tags["Titel"] == e.title and tags["Medienart"] == "Hörbuch"
    # Vorgabe seit 0.2.4: Album = Titel, das Thema steht in Gruppierung/TV-Sendung
    assert tags["Album"] == e.title and tags["Gruppierung"] == "Tatort" and tags["TV-Sendung (Thema)"] == "Tatort"
    assert md.transcript == "Hallo.\nWelt." and "Zeichen" in tags["Transkript"]
    assert len(md.covers) == 1 and Image.open(io.BytesIO(md.covers[0])).size == (1000, 1000)
    assert read_mvw_ids(out) == ["abc="]
    ch = read_chapters(out)
    assert [c.title for c in ch.chapters] == ["Die Welle (Hörfassung)", "Zweiter Teil beginnt."]
    assert ch.has_images
    # Bildtexte (seit 0.2.8) in der Datei vermerkt: oben „Kapitel X: Hörbuchtitel“, unten bei einer
    # Einzelsendung der Kapiteltitel (erstes Kapitel leer); hier ohne unscharfen Rand → pad 0
    from mutagen.mp4 import MP4

    from tv2m4b import chapter_captions

    rec = chapter_captions.read(MP4(out).tags)
    assert [(c.top, c.bottom, c.episode) for c in rec.chapters] == [
        ("Kapitel Eins: Die Welle (Hörfassung)", "", None),
        ("Kapitel Zwei: Die Welle (Hörfassung)", "Zweiter Teil beginnt.", None)]
    assert "chapter_captions" not in str(md.tags)  # technisches Feld nicht in „Alle Felder“
    assert not (s.work_path / "jobs" / j.job_id).exists()  # aufgeräumt
    assert any(ev.kind == "finished" for ev in events)
    # Cover-Paket für den Editor: 10 Vorschläge + Ausgangsbilder
    from tv2m4b import cover

    from tv2m4b import cover_cache

    root = cover_cache.cache_root(s.work_path)
    pkg = cover.read_package(out, root)
    assert pkg is not None and pkg.images_from == "cache" and len(pkg.styles) == 10 and len(pkg.variants) == 10
    assert pkg.content.title == e.title and pkg.content.is_ad and pkg.content.sources
    assert cover_cache.read_meta(root / pkg.cache_id)["archive_file"] == str(out)
    from mutagen.mp4 import MP4

    assert not any("cover_sources" in k or "cover_variants" in k for k in MP4(out).tags.keys())  # keine Bilder in der Datei
