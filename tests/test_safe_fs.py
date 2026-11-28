"""Sicheres Löschen (seit 0.3.3, Veröffentlichungs-Check A1): nie außerhalb des Arbeitsbereichs.

Angriffsszenario: Eine präparierte M4B-Datei trägt als Cover-Kennung „../../opfer“; beim
Speichern des Covers löschte tv2m4b bis 0.3.2 Unterordner wie ``<kennung>/sources`` – also
außerhalb des Cover-Speichers. Ebenso eine manipulierte Gruppen-Kennung in ``queue.json``.
"""

import os
import shutil
from pathlib import Path

import pytest
from mutagen.mp4 import MP4, MP4FreeForm

from tv2m4b import cover, cover_cache, safe_fs
from tv2m4b.models import Episode, EpisodeJob, QueueGroup, group_from_dict, group_to_dict


def _victim(tmp_path: Path) -> Path:
    v = tmp_path / "opfer"
    for kind in ("sources", "collage", "frames", "variants"):
        (v / kind).mkdir(parents=True)
        (v / kind / "wichtig.txt").write_text("nicht löschen")
    return v


def test_remove_tree_only_inside_base(tmp_path: Path):
    base = tmp_path / "arbeit"
    (base / "jobs" / "abc").mkdir(parents=True)
    victim = _victim(tmp_path)
    assert not safe_fs.remove_tree(base / "jobs" / ".." / ".." / "opfer", base)  # Ausbruch per ..
    assert not safe_fs.remove_tree(base, base)  # nie den Basisordner selbst
    assert (victim / "sources" / "wichtig.txt").exists() and base.exists()
    link = base / "jobs" / "link"
    os.symlink(victim, link)  # Ausbruch über symbolische Verknüpfung
    assert not safe_fs.remove_tree(link, base) and victim.exists()
    assert safe_fs.remove_tree(base / "jobs" / "abc", base) and not (base / "jobs" / "abc").exists()


def test_is_safe_id():
    assert safe_fs.is_safe_id("0123456789abcdef") and safe_fs.is_safe_id("a" * 40)
    for bad in ("", "../..", "abc", "ABCDEF12", "abcd/1234", "..", "a" * 41, "0123456789abcdeg"):
        assert not safe_fs.is_safe_id(bad), bad


def test_crafted_m4b_cover_id_cannot_delete_outside(m4b_file: Path, tmp_path: Path):
    root = tmp_path / "arbeit" / "cover"
    root.mkdir(parents=True)
    victim = _victim(tmp_path)
    book = tmp_path / "praepariert.m4b"
    shutil.copy(m4b_file, book)
    m = MP4(book)
    if m.tags is None:
        m.add_tags()
    content = cover.CoverContent(title="Test", sources=[cover.to_jpeg(cover.Image.new("RGB", (64, 36)), 80)])
    pkg = cover.build_package(content, cover.CoverStyle(), seed=1)
    cover.write_package(m.tags, pkg)
    m.tags[cover_cache.TAG_KEY] = [MP4FreeForm(b"../../opfer")]  # Angriff
    m.save()
    assert cover_cache.read_cache_id(book) == ""  # ungültige Kennung wird verworfen
    loaded = cover.read_package(book, root)
    assert loaded is not None and loaded.cache_id == ""
    loaded.content.sources = content.sources
    cover.save_images(root, loaded, book)  # vergibt eine neue, gültige Kennung
    assert safe_fs.is_safe_id(loaded.cache_id) and (root / loaded.cache_id / "sources").is_dir()
    assert all((victim / k / "wichtig.txt").exists() for k in ("sources", "collage", "frames", "variants"))  # … Opfer bleibt
    with pytest.raises(ValueError):
        cover_cache.write(root, "../../opfer", sources=[b"x"])
    assert cover_cache.read(root, "../../opfer") is None


def test_queue_group_id_sanitized(tmp_path: Path):
    g = QueueGroup(title="T", jobs=[EpisodeJob(episode=Episode(id="1", channel="ARD", topic="T", title="F"))])
    d = group_to_dict(g)
    d["id"] = "../../opfer"
    g2 = group_from_dict(d)
    assert safe_fs.is_safe_id(g2.id) and g2.id != "../../opfer"
    d["id"] = g.id
    assert group_from_dict(d).id == g.id  # gültige Kennungen bleiben


def test_pipeline_remove_group_stays_inside(tmp_path: Path):
    from tv2m4b.pipeline import QueueStore

    victim = _victim(tmp_path)
    store = QueueStore(tmp_path / "arbeit")
    store.add_group("T", [Episode(id="1", channel="ARD", topic="T", title="F")])
    g = store.groups[0]
    g.id = "../../opfer"  # wie aus einer manipulierten queue.json (ohne Prüfung beim Laden)
    assert store.remove_group(g.id) and not store.groups  # Eintrag weg …
    assert all((victim / k / "wichtig.txt").exists() for k in ("sources", "collage", "frames", "variants"))  # … Opfer bleibt
