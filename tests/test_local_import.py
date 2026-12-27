"""Eigene Videodateien (seit 0.4.0): Namen, Prüfung, Pipeline – das Original bleibt unangetastet."""

import hashlib
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from tv2m4b import local_import as li
from tv2m4b import series
from tv2m4b.app_paths import find_tool
from tv2m4b.config import Settings
from tv2m4b.ffmpeg_tools import Track, probe
from tv2m4b.models import EpisodeState, GroupState, group_from_dict, group_to_dict
from tv2m4b.pipeline import Pipeline, QueueStore

needs_tools = pytest.mark.skipif(not (find_tool("ffmpeg") and find_tool("ffprobe") and shutil.which("afconvert")),
                                 reason="ffmpeg/afconvert fehlen")


def ident(*names):
    return [(c.series, c.season, c.number, c.title) for c in li.identify([Path("/v") / n for n in names])]


# -- Namen --------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("Downloads/Die.Kueste.S01E02.Der.Sturm.German.DL.1080p.WEB.x264-ABC.mkv", ("Die Kueste", 1, 2, "Der Sturm")),
    ("Downloads/Küste - 1x03 - Ebbe.mp4", ("Küste", 1, 3, "Ebbe")),
    ("Downloads/Küste_S02E10.mkv", ("Küste", 2, 10, "")),
    ("Downloads/Küste S01E01E02 Doppelfolge.mkv", ("Küste", 1, 1, "Doppelfolge")),
    ("Die Küste/Staffel 1/02 - Der Sturm.mkv", ("Die Küste", 1, 2, "Der Sturm")),
    ("Die Küste/Season 03/Die Küste - Folge 4 - Flut.mkv", ("Die Küste", 3, 4, "Flut")),
    ("Die Küste Staffel 2/Folge 5.mkv", ("Die Küste", 2, 5, "")),
    ("Downloads/Der Fall Teil 2.mp4", ("Der Fall", None, 2, "")),
    ("Filme/Ein Sommer (2019).mkv", ("", None, None, "Ein Sommer (2019)")),
    ("Filme/12 Monate.mkv", ("", None, None, "12 Monate")),
])
def test_identify_single(name, expected):
    assert ident(name) == [expected]


def test_identify_uses_neighbours():
    assert ident("Reise/01 Start.mp4", "Reise/02 Ziel.mp4") == [("Reise", None, 1, "Start"), ("Reise", None, 2, "Ziel")]
    assert ident("Reise/Nord (1/2).mp4".replace("/2", "-2"), "Reise/Folge 2.mp4")[1] == ("Reise", None, 2, "")
    a = ident("Reise/Nord Teil 1.mp4", "Reise/Sued Teil 2.mp4")
    assert a == [("Reise", None, 1, "Nord"), ("Reise", None, 2, "Sued")]
    # zerlegte Umlaute (macOS) werden vereinheitlicht
    assert ident("Downloads/Ku\u0308ste S01E01.mkv")[0][0] == "Küste"


@pytest.mark.parametrize("season, number, title, label", [
    (1, 2, "Der Sturm", "S1·E2 – Der Sturm"), (1, 2, "", "S1·E2"), (None, 3, "Ebbe Teil 1", "Folge 3 – Ebbe"),
    (None, 3, "", "Folge 3"), (2, 11, "Küste", "S2·E11 – Küste")])
def test_episode_title_keeps_number_readable(season, number, title, label):
    c = li.Candidate(Path("/v/x.mkv"), "Die Küste", season, number, title)
    ep = c.to_episode("Ich")
    n = series.parse_number(ep.title)
    assert (n.season, n.episode) == (season, number)
    assert series.chapter_title(ep) == label
    assert ep.channel == "Ich" and ep.topic == "Die Küste" and ep.is_local


def test_scan_sorting_and_skips(tmp_path: Path):
    for n in ("a/Folge 10.mkv", "a/Folge 2.MKV", "a/.versteckt.mkv", "a/film-sample.mkv", "a/Sample/x.mkv", "a/text.txt",
              "b/X.photoslibrary/v.mov", ".geheim/y.mp4", "a/._Folge 2.mkv"):
        (tmp_path / n).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "a/link.mkv").symlink_to(tmp_path / "a/Folge 10.mkv")
    assert [p.name for p in li.scan([tmp_path])] == ["Folge 2.MKV", "Folge 10.mkv"]
    # Datei und Ordner überschneiden sich → nur einmal
    assert len(li.scan([tmp_path / "a/Folge 10.mkv", tmp_path])) == 2


def test_group_per_season_or_single():
    cs = li.identify([Path("/v") / n for n in ("K/Staffel 1/2 B.mkv", "K/Staffel 1/1 A.mkv", "K/Staffel 1/Extra.mkv",
                                               "K/Staffel 2/1 C.mkv", "K/Staffel 2/2 D.mkv", "Filme/Film.mkv")])
    books = li.group(cs)
    assert [(t, [c.title for c in x]) for t, x in books] == [
        ("K – Staffel 1", ["A", "B", "Extra"]), ("K – Staffel 2", ["C", "D"]), ("Film", ["Film"])]
    single = li.group(cs, per_season=False)
    assert len(single) == 6 and "A (S01/E01)" in [t for t, _ in single]  # Nummer bleibt erkennbar


# -- Spuren und Untertitel ------------------------------------------------------

def test_track_choice():
    en, de = Track(0, "aac", "eng", default=True), Track(1, "aac", "ger")
    ad = Track(2, "aac", "ger", "Audiodeskription")
    en_ad, com = Track(3, "aac", "eng", "Audio Description"), Track(4, "aac", "ger", "Kommentar des Regisseurs")
    assert li.pick_audio_track([en, de, ad]) == 2 and li.pick_audio_track([en, de, en_ad, com]) == 1
    assert li.pick_audio_track([en]) == 0 and li.pick_audio_track([en, en_ad]) == 3 and li.pick_audio_track([]) == 0
    subs = [Track(0, "hdmv_pgs_subtitle", "ger"), Track(1, "subrip", "eng"), Track(2, "subrip", "ger", forced=True),
            Track(3, "ass", "deu")]
    assert li.pick_subtitle_track(subs, "ger") == 3 and li.pick_subtitle_track(subs, "eng") == 1
    assert li.pick_subtitle_track(subs, "fra") == -1 and li.pick_subtitle_track(subs[:1], "ger") == -1


def test_sidecar_files_and_encoding(tmp_path: Path):
    v = tmp_path / "Film.mkv"
    for n in ("Film.mkv", "Film.en.srt", "Film.de.forced.srt", "Film 2.srt", "poster.jpg", "Film.jpg", "anderes.jpg"):
        (tmp_path / n).write_bytes(b"x")
    assert li.find_subtitle(v, "ger") == ""  # nur Englisch bzw. „forced“ → passt nicht zum deutschen Ton
    assert li.find_subtitle(v, "eng").endswith("Film.en.srt")
    (tmp_path / "Film.srt").write_bytes(b"x")
    assert li.find_subtitle(v, "ger").endswith("Film.srt")
    (tmp_path / "Film.de.srt").write_bytes(b"x")
    assert li.find_subtitle(v, "ger").endswith("Film.de.srt")
    assert [Path(p).name for p in li.find_images(v)] == ["Film.jpg", "poster.jpg"]
    for enc in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
        assert li.decode_text("Größe – „Übung“".encode(enc)) == "Größe – „Übung“"
    ttml = tmp_path / "x.ttml"
    ttml.write_bytes("<?xml version='1.0' encoding='ISO-8859-1'?><tt><p begin='0s' end='2s'>Grüße.</p></tt>".encode("latin-1"))
    from tv2m4b.models import Episode
    from tv2m4b.subtitles import parse_subtitles

    data = li.load_subtitle(Episode("i", "", "", "t", local_path="x", local_subtitle=str(ttml)), tmp_path)
    assert parse_subtitles(data)[0].text == "Grüße."
    ep = Episode("i", "", "", "t", local_path="x", local_subtitle=str(tmp_path / "weg.srt"),
                 local_images=[str(tmp_path / "poster.jpg"), "/gibt/es/nicht.jpg"])
    assert li.load_subtitle(ep, tmp_path) is None and li.load_images(ep) == []  # nur Protokoll, kein Abbruch


def test_protected_and_broken_files(tmp_path: Path, monkeypatch):
    f = tmp_path / "Kauf.m4v"
    f.write_bytes(b"x")
    out = '{"format": {"duration": "60"}, "streams": [{"codec_type": "audio", "codec_name": "aac", "codec_tag_string": "drms"}]}'
    monkeypatch.setattr("tv2m4b.ffmpeg_tools.tool", lambda n: n)
    monkeypatch.setattr("tv2m4b.ffmpeg_tools.subprocess.run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert "kopiergeschützt" in li.inspect(li.Candidate(f)).error
    monkeypatch.setattr("tv2m4b.ffmpeg_tools.subprocess.run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "Invalid data"))
    assert "nicht lesbar" in li.inspect(li.Candidate(f)).error
    out = '{"format": {"duration": "60"}, "streams": [{"codec_type": "video", "codec_name": "h264"}]}'
    monkeypatch.setattr("tv2m4b.ffmpeg_tools.subprocess.run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert li.inspect(li.Candidate(f)).error == "keine Tonspur"


def test_old_queue_still_loads():
    g = QueueStoreGroup()
    d = group_to_dict(g)
    for k in ("local_path", "audio_track", "subtitle_track", "local_subtitle", "local_images"):
        d["jobs"][0]["episode"].pop(k)
    ep = group_from_dict(d).jobs[0].episode
    assert not ep.is_local and ep.subtitle_track == -1 and ep.local_images == []


def QueueStoreGroup():
    from tv2m4b.models import Episode, EpisodeJob, QueueGroup

    return QueueGroup("t", [EpisodeJob(Episode("i", "ZDF", "x", "y"))])


# -- Pipeline mit echten Dateien -----------------------------------------------------

SRT = "1\n00:00:00,500 --> 00:00:04,000\nDer Tag beginnt früh.\n\n2\n00:00:05,000 --> 00:00:08,000\nDann kommt der Wind.\n"


@pytest.fixture(scope="module")
def season(tmp_path_factory) -> Path:
    """Staffel mit zwei Folgen: mkv mit zwei Tonspuren und eingebetteten Untertiteln, mp4 mit SRT-Datei."""
    root = tmp_path_factory.mktemp("videos") / "Die Küste" / "Staffel 1"
    root.mkdir(parents=True)
    ff = find_tool("ffmpeg")
    srt = root.parent / "quelle.srt"
    srt.write_text(SRT, encoding="utf-8")
    video = ["-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=12"]
    tones = ["-f", "lavfi", "-i", "sine=f=300:d=12", "-f", "lavfi", "-i", "sine=f=900:d=12"]
    base = [ff, "-v", "error", "-y"]
    subprocess.run(base + video + tones + ["-i", str(srt), "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
                   "-c:v", "mpeg4", "-c:a", "flac", "-c:s", "srt", "-metadata:s:a:0", "language=eng",
                   "-metadata:s:a:1", "language=ger", "-metadata:s:a:1", "title=Audiodeskription",
                   "-metadata:s:s:0", "language=ger", str(root / "01 - Der Sturm.mkv")], check=True)
    subprocess.run(base + video + tones[:4] + ["-map", "0:v", "-map", "1:a", "-c:v", "mpeg4", "-c:a", "flac",
                   "-metadata", "comment=PRIVATER-ORT", str(root / "02 - Ebbe & Flut.mkv")], check=True)
    (root / "02 - Ebbe & Flut.srt").write_bytes(SRT.encode("cp1252"))
    srt.unlink()
    return root.parent


def digest(root: Path) -> dict:
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def setup(tmp_path: Path):
    s = Settings(base=tmp_path / "app")
    s.ensure_dirs()
    s.cover_frame_count, s.max_retries = 0, 1
    store = QueueStore(s.work_path)
    events = []
    return s, store, Pipeline(store, lambda: s, events.append), events


def add(store, season):
    (title, items), = li.group(li.collect([season]))
    return store.add_group(title, [c.to_episode() for c in items])


@needs_tools
def test_collect_real_files(season: Path):
    seen = []
    a, b = li.collect([season], lambda f, t: seen.append(f))
    assert seen[-1] == 1.0 and not a.error and not b.error
    assert (a.series, a.season, a.number, a.title) == ("Die Küste", 1, 1, "Der Sturm")
    assert len(a.audio_tracks) == 2 and a.audio_track == 1 and a.subtitle_track == 0  # deutsche Hörfassung
    assert a.episode_title() == "Der Sturm (Hörfassung) (S01/E01)"
    assert b.subtitle_file.endswith("Flut.srt") and 11 < b.duration < 13
    assert a.id != b.id and a.id.startswith("local-") and probe(a.path).audio_tracks[1].title == "Audiodeskription"
    a.choose_audio(0)
    assert a.subtitle_track == -1  # englischer Ton: deutsche Untertitel passen nicht


@needs_tools
def test_season_to_audiobook_keeps_originals(season: Path, setup):
    from mutagen.mp4 import MP4

    from tv2m4b.mp4chapters import read_chapters
    from tv2m4b.tagging import read_mvw_ids

    s, store, pipe, _ = setup
    before = digest(season)
    g = add(store, season)
    ids = [j.episode.id for j in g.jobs]
    for j in g.jobs:
        pipe._download(g, j)
        assert j.state == EpisodeState.DOWNLOADED
        assert not list(store.job_dir(j).glob("video*"))  # nichts kopiert
        pipe._process_episode(g, j)
        assert j.state == EpisodeState.READY and "Der Tag beginnt früh." in j.transcript
        assert j.video_info["container_tags"] == {}
    assert digest(season) == before
    pipe._encode_group(g)
    assert g.state == GroupState.DONE and digest(season) == before
    out = Path(g.output_file)
    assert out.name.startswith("Die-Küste_Staffel-1_")
    tags = MP4(out).tags
    assert tags["©nam"] == ["Die Küste – Staffel 1"] and tags["©ART"] == [li.DEFAULT_AUTHOR]
    assert tags["©grp"] == ["Die Küste"] and "aus eigenen Videodateien" in tags["©cmt"][0]
    raw = out.read_bytes()
    assert b"MediathekViewWeb" not in raw and str(season).encode() not in raw and b"PRIVATER-ORT" not in raw
    assert [c.title for c in read_chapters(out).chapters] == ["S1·E1 – Der Sturm", "S1·E2 – Ebbe & Flut"]
    assert read_mvw_ids(out) == ids  # „schon archiviert“ wird erkannt


@needs_tools
def test_selected_audio_track_is_used(season: Path, tmp_path: Path):
    """Spur 0 = 300 Hz, Spur 1 = 900 Hz: Nulldurchgänge des extrahierten Tons zählen."""
    from tv2m4b.ffmpeg_tools import extract_audio

    f = season / "Staffel 1" / "01 - Der Sturm.mkv"
    freqs = []
    for track in (0, 1):
        flac = tmp_path / f"{track}.flac"
        extract_audio(f, flac, 12, True, True, audio_track=track)
        raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(flac), "-t", "1", "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        import array

        x = array.array("h", raw)
        freqs.append(sum(1 for a, b in zip(x, x[1:]) if a < 0 <= b))
    assert abs(freqs[0] - 300) < 10 and abs(freqs[1] - 900) < 20


@needs_tools
def test_remove_undo_cancel_and_restart_keep_originals(season: Path, setup):
    s, store, pipe, _ = setup
    before = digest(season)
    g = add(store, season)
    j = g.jobs[0]
    pipe._download(g, j)
    # Abbruch mitten in der Verarbeitung
    from tv2m4b.ffmpeg_tools import Cancelled

    pipe.cancel.set()
    with pytest.raises(Cancelled):
        pipe._process_episode(g, j)
    pipe.cancel.clear()
    assert digest(season) == before
    # Neustart: Zustand bleibt, Pfad und Tonspur überleben das Speichern
    store.save()
    again = QueueStore(s.work_path)
    ep = again.groups[0].jobs[0].episode
    assert ep == j.episode and again.groups[0].jobs[0].state == EpisodeState.DOWNLOADED
    # Entfernen, rückgängig, noch einmal entfernen
    ids = [x.job_id for x in again.groups[0].jobs]
    assert again.remove_jobs(ids) == (2, 0) and digest(season) == before
    assert again.undo()[0] and again.groups[0].jobs[0].episode == ep
    assert again.remove_group(again.groups[0].id) and digest(season) == before


@needs_tools
def test_missing_file_fails_clearly_and_retry_works(season: Path, setup, tmp_path: Path):
    s, store, pipe, events = setup
    disk = tmp_path / "platte"
    shutil.copytree(season, disk)
    g = add(store, disk)
    disk.rename(tmp_path / "abgezogen")
    pipe.start()
    for t in pipe._threads:
        t.join(20)
    assert not pipe.running
    j = g.jobs[0]
    assert j.state == EpisodeState.FAILED and "Laufwerk" in j.error
    assert any(e.kind == "error" for e in events)
    (tmp_path / "abgezogen").rename(disk)
    assert store.retry() == 2
    pipe.start()
    for _ in range(600):
        if not pipe.running:
            break
        threading.Event().wait(0.1)
    assert g.state == GroupState.DONE and len(li.scan([disk])) == 2


def test_empty_topic_is_not_replaced_by_title():
    from tv2m4b.tagging import topic_from_tags

    assert topic_from_tags({"©grp": [""], "tvsh": [""], "©alb": ["Film"]}) == ""
    assert topic_from_tags({"©alb": ["Alt"]}) == "Alt" and topic_from_tags({"tvsh": ["T"], "©alb": ["A"]}) == "T"
