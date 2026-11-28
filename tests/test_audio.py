"""Audioextraktion: schnelle lineare Lautheitsanpassung (Standard) und dynamischer Modus."""

import subprocess
from pathlib import Path

import pytest

from tv2m4b import ffmpeg_tools as ft
from tv2m4b.app_paths import find_tool

SUMMARY = """[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:         -23.0 LUFS
    Threshold: -33.4 LUFS

  Loudness range:
    LRA:         5.3 LU
"""


def test_parse_loudness_and_gain():
    assert ft.parse_integrated_loudness(SUMMARY) == -23.0
    assert ft.parse_integrated_loudness("nichts") is None
    assert ft.gain_for(-23.0) == 5.0
    assert ft.gain_for(-60.0) == 20.0  # begrenzt
    assert ft.gain_for(None) == 0.0


needs_ffmpeg = pytest.mark.skipif(not find_tool("ffmpeg"), reason="ffmpeg nicht vorhanden (scripts/fetch_ffmpeg.sh)")


@pytest.fixture
def quiet_video(tmp_path: Path) -> Path:
    """30 s leiser Ton (ca. -32 LUFS) mit zwei Pausen – als MP4 mit AAC wie aus der Mediathek."""
    out = tmp_path / "leise.mp4"
    expr = "0.03*sin(2*PI*440*t)*between(mod(t,10),0,8)"  # alle 10 s eine 2-s-Pause
    subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"aevalsrc='{expr}|{expr}':s=44100:d=30", "-c:a", "aac", "-b:a", "128k", str(out)], check=True)
    return out


@needs_ffmpeg
@pytest.mark.parametrize("dynamic", [False, True])
def test_extract_reaches_target_loudness(quiet_video: Path, tmp_path: Path, dynamic: bool):
    phases = []
    out = tmp_path / f"a_{dynamic}.flac"
    silences = ft.extract_audio(quiet_video, out, 30, True, False, progress=lambda f, p: phases.append(p),
                                dynamic=dynamic)
    lufs = ft.measure_loudness(out, 30)
    assert lufs is not None and abs(lufs - ft.TARGET_LUFS) < 1.0
    assert len(silences) >= 2  # Pausen bei 8–10 s und 18–20 s
    if dynamic:
        assert set(phases) == {"Audio extrahieren (Dynamik angleichen)"}
    else:
        assert phases[0] == "Lautheit messen" and phases[-1] == "Audio extrahieren"
    info = ft.probe(out)
    assert abs(info.duration - 30) < 0.5 and info.audio_channels == 2


@needs_ffmpeg
def test_extract_without_normalization_keeps_level(quiet_video: Path, tmp_path: Path):
    out = tmp_path / "roh.flac"
    ft.extract_audio(quiet_video, out, 30, False, True)
    assert ft.measure_loudness(out, 30) < -25  # unverändert leise
    assert ft.probe(out).audio_channels == 1  # Mono


def _video(tmp_path: Path, source: str, name: str) -> Path:
    out = tmp_path / name
    subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", source,
                    "-t", "70", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(out)], check=True)
    return out


@needs_ffmpeg
@pytest.mark.parametrize("source,expected", [
    ("mandelbrot=size=640x360:rate=5", 3),     # sich stetig änderndes Bild: 3 gleichmäßig verteilte Bilder
    ("smptebars=size=640x360:rate=5", 1),      # Standbild: Ausweichstellen auch gleich → nur eins
    ("color=black:size=640x360:rate=5", 0),    # Schwarzbild → keins
])
def test_extract_cover_frames(tmp_path: Path, source: str, expected: int):
    from tv2m4b.config import Settings
    from tv2m4b.models import Episode
    from tv2m4b.pipeline import Pipeline, QueueStore

    video = _video(tmp_path, source, "v.mp4")
    store = QueueStore(tmp_path / "work")
    g = store.add_group("x", [Episode(id="1", channel="ARD", topic="T", title="T", duration=70)])
    p = Pipeline(store, lambda: Settings(base=tmp_path), lambda ev: None)
    d = store.job_dir(g.jobs[0])
    frames = p._extract_frames(g, g.jobs[0], video, d, 70, 3)
    assert len(frames) == expected
    assert all((d / f["file"]).exists() for f in frames)
    if expected == 3:
        # Bereich 2,1 … 67,9 s in drei Abschnitte, Bild jeweils in der Mitte
        assert [round(f["t"]) for f in frames] == [13, 35, 57]
        # 50 gewünscht, aber 70 s Video: Mindestabstand 10 s begrenzt auf 6 Bilder
        many = p._extract_frames(g, g.jobs[0], video, d, 70, 50)
        assert 5 <= len(many) <= 6
        ts = sorted(f["t"] for f in many)
        assert ts[0] >= 2 and ts[-1] <= 68


def test_frame_allocation_and_times():
    from tv2m4b.pipeline import allocate_frames, frame_times, pick_evenly

    assert allocate_frames(50, [3600]) == [50]
    # Serie: Summe immer genau 50, längere Folgen bekommen mehr, jede mind. 3
    c = allocate_frames(50, [600, 1800, 3600, 1200])
    assert sum(c) == 50 and min(c) >= 3 and c[2] == max(c) and c[0] == min(c)
    assert sum(allocate_frames(50, [1800] * 20)) == 50          # 20 Folgen → je 2–3
    assert allocate_frames(0, [100, 200]) == [0, 0]
    assert allocate_frames(5, [0, 0]) in ([3, 2], [2, 3])        # unbekannte Dauer → gleichmäßig
    # Zeiten: Länge egal, Zahl fest; Ränder frei
    t, step = frame_times(3 * 3600, 50)
    assert len(t) == 50 and t[0] > 0.03 * 3 * 3600 and t[-1] < 0.97 * 3 * 3600
    assert len(frame_times(15 * 60, 50)[0]) == 50                # 15 min: alle ~17 s
    assert len(frame_times(5 * 60, 50)[0]) == 28                 # 5 min: Mindestabstand 10 s
    assert frame_times(0, 50) == ([], 0.0)
    assert pick_evenly(list(range(10)), 3) == [1, 5, 8]
    assert pick_evenly([1, 2], 5) == [1, 2]


def test_collect_frames_trims_to_total(tmp_path: Path):
    from tv2m4b.config import Settings
    from tv2m4b.models import Episode
    from tv2m4b.pipeline import Pipeline, QueueStore

    store = QueueStore(tmp_path / "work")
    g = store.add_group("Serie", [Episode(id=str(i), channel="ARD", topic="T", title=f"Folge {i}", duration=1800)
                                  for i in (1, 2)])
    for j, n in zip(g.jobs, (20, 2)):                            # Folge 2 hat nur 2 Bilder
        j.audio_duration = 1800
        d = store.job_dir(j) / "frames"
        d.mkdir(parents=True, exist_ok=True)
        j.cover_frames = []
        for k in range(n):
            (d / f"f_{k:03d}.jpg").write_bytes(b"x")
            j.cover_frames.append({"file": f"frames/f_{k:03d}.jpg", "t": 60.0 * (k + 1)})
    p = Pipeline(store, lambda: Settings(base=tmp_path, cover_frame_count=10), lambda ev: None)
    frames, labels = p._collect_frames(g)
    assert len(frames) == 10                                     # 8 aus Folge 1 + 2 aus Folge 2
    assert sum(lab.startswith("Folge 2") for lab in labels) == 2
    p = Pipeline(store, lambda: Settings(base=tmp_path, cover_frame_count=0), lambda ev: None)
    assert p._collect_frames(g) == ([], [])
