import io
import shutil
import subprocess
from pathlib import Path

import pytest
from mutagen.mp4 import MP4, MP4Cover
from PIL import Image

from tv2m4b.mp4chapters import Chapter, iter_box_tree, read_chapters, write_chapters


def jpeg(color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1000, 1000), color).save(buf, "JPEG")
    return buf.getvalue()


def test_write_and_read_chapters_with_images(m4b_file: Path, tmp_path: Path):
    out = tmp_path / "out.m4b"
    chapters = [Chapter(0, "Anfang – äöüß", jpeg("red")), Chapter(30.5, "Mitte", jpeg("green")),
                Chapter(60, "Ende", None)]
    write_chapters(m4b_file, out, chapters)

    res = read_chapters(out)
    assert res.source == "quicktime"
    assert [c.title for c in res.chapters] == ["Anfang – äöüß", "Mitte", "Ende"]
    assert [round(c.start, 2) for c in res.chapters] == [0, 30.5, 60]
    assert res.has_images
    # fehlendes Bild wird mit dem vorherigen aufgefüllt
    assert res.chapters[2].image == res.chapters[1].image

    # mutagen liest Nero-Kapitel und Audio unverändert
    m = MP4(out)
    assert [c.title for c in m.chapters] == ["Anfang – äöüß", "Mitte", "Ende"]
    assert abs(m.info.length - MP4(m4b_file).info.length) < 0.01

    # moov steht vor mdat (fast start), udta direkt nach mvhd
    tree = [(d, t) for d, t, _ in iter_box_tree(out)]
    top = [t for d, t in tree if d == 0]
    assert top.index(b"moov") < top.index(b"mdat")
    moov_children = [t for d, t in tree if d == 1]
    assert moov_children[:2] == [b"mvhd", b"udta"]


def test_tags_after_chapters_keep_offsets(m4b_file: Path, tmp_path: Path):
    """mutagen vergrößert moov – Audio und Kapitelbilder müssen danach noch stimmen."""
    out = tmp_path / "out.m4b"
    write_chapters(m4b_file, out, [Chapter(0, "A", jpeg("blue")), Chapter(45, "B", jpeg("yellow"))])
    before = read_chapters(out)
    m = MP4(out)
    m["©nam"] = ["Titel"]
    m["©lyr"] = ["x" * 200_000]  # großes Transkript
    m["covr"] = [MP4Cover(jpeg("purple"), MP4Cover.FORMAT_JPEG)]
    m.save()
    after = read_chapters(out)
    assert [c.image for c in after.chapters] == [c.image for c in before.chapters]
    assert subprocess.run(["afinfo", str(out)], capture_output=True).returncode == 0


def test_rewrite_replaces_old_chapter_tracks(m4b_file: Path, tmp_path: Path):
    a, b = tmp_path / "a.m4b", tmp_path / "b.m4b"
    write_chapters(m4b_file, a, [Chapter(0, "Alt", jpeg("red"))])
    write_chapters(a, b, [Chapter(0, "Neu 1"), Chapter(20, "Neu 2")])
    res = read_chapters(b)
    assert [c.title for c in res.chapters] == ["Neu 1", "Neu 2"]
    assert not res.has_images
    traks = [t for d, t, _ in iter_box_tree(b) if t == b"trak"]
    assert len(traks) == 2  # Audio + Text, alte Spuren entfernt


@pytest.mark.skipif(not shutil.which("swift"), reason="Swift/AVFoundation nicht verfügbar")
def test_avfoundation_sees_chapter_images(m4b_file: Path, tmp_path: Path):
    """Prüfung mit Apples eigenem Framework (wie Apple Books)."""
    out = tmp_path / "out.m4b"
    write_chapters(m4b_file, out, [Chapter(0, "Eins", jpeg("red")), Chapter(40, "Zwei", jpeg("green"))])
    script = Path(__file__).resolve().parent.parent / "scripts" / "verify_chapters.swift"
    r = subprocess.run(["swift", str(script), str(out)], capture_output=True, text=True, timeout=300)
    assert "Kapitel: 2" in r.stdout, r.stdout + r.stderr
    assert r.stdout.count("Byte Bild") == 2
    assert " 0 Byte Bild" not in r.stdout
