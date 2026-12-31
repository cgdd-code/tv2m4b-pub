"""Serienerkennung, Verschieben, Drag & Drop und Rückgängig."""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tv2m4b import series  # noqa: E402
from tv2m4b.models import Episode, EpisodeState, GroupState  # noqa: E402
from tv2m4b.pipeline import QueueStore  # noqa: E402


def ep(eid, title, topic="Serie", ts=1000, channel="ARD"):
    return Episode(id=eid, channel=channel, topic=topic, title=title, duration=600, timestamp=ts)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# -- Folgennummern -----------------------------------------------------------

@pytest.mark.parametrize("title,expected", [
    ("Krank durch Krach (S2026/E11) (Audiodeskription)", (2026, 11, None)),
    ("Babylon Berlin S01E02", (1, 2, None)),
    ("Babylon Berlin S1 E2", (1, 2, None)),
    ("Staffel 2, Folge 5: Der Fall", (2, 5, None)),
    ("Der Fall (2/6)", (None, 2, 6)),
    ("Folge 3 von 8", (None, 3, 8)),
    ("Der Fall - Teil 2", (None, 2, None)),
    ("Episode 12 - Finale", (None, 12, None)),
    ("2. Teil: Die Rückkehr", (None, 2, None)),
    ("Der Prozess - Teil II", (None, 2, None)),
    ("Zweiter Teil", (None, 2, None)),
    ("Teil drei", (None, 3, None)),
])
def test_parse_number(title, expected):
    n = series.parse_number(title)
    assert n is not None and (n.season, n.episode, n.total) == expected


@pytest.mark.parametrize("title", ["Tatort: Die Welle", "Hörspiel 1984", "Das Jahr 2026", "Folge (0/0)"])
def test_parse_number_none(title):
    assert series.parse_number(title) is None


def test_labels_and_chapter_title():
    assert series.parse_number("X S01E02").label == "S1·E2"
    assert series.parse_number("X (2/6)").label == "Folge 2/6"
    e = ep("a", "Terra X: Krank durch Krach (S2026/E11) (Audiodeskription)", topic="Terra X")
    assert series.chapter_title(e) == "S2026·E11 – Krank durch Krach"


# -- Gruppierung -------------------------------------------------------------

def test_analyze_groups_sorts_and_ignores_tatort():
    cands = [
        ("j3", ep("3", "Lesch: Thema C (S2026/E03)", "Lesch", ts=30)),
        ("j1", ep("1", "Lesch: Thema A (S2026/E01)", "Lesch", ts=10)),
        ("j2", ep("2", "Lesch: Thema B (S2026/E02)", "Lesch", ts=20)),
        ("t1", ep("t1", "Die Welle", "Tatort", ts=5)),
        ("t2", ep("t2", "Der Schrei", "Tatort", ts=6)),
    ]
    props = series.analyze(cands)
    assert len(props) == 1
    p = props[0]
    assert p.job_ids == ["j1", "j2", "j3"]
    assert p.title == "Lesch – Staffel 2026"
    assert not p.missing and not p.duplicates


def test_two_part_episodes_are_not_duplicates():
    """Zweiteiler tragen dieselbe Folgennummer („Der Bergdoktor“, bis 0.4.1 fiel je ein Teil weg)."""
    assert series.parse_number("Herzschmerzen (2) (S18/E08)").label == "S18·E8 (2)"
    assert series.parse_number("Durch eisige Höhen (Teil 1) (S03/E01)").label == "S3·E1 (1)"
    assert series.parse_number("Der Fall (2)") is None  # ohne Folge keine Deutung als Teil
    e = ep("x", "Herzschmerzen (2) (S18/E08) (Audiodeskription)", "Der Bergdoktor")
    assert series.chapter_title(e) == "S18·E8 (2) – Herzschmerzen"
    names = ["B (2) (S18/E02)", "B (1) (S18/E02)", "A - Bergkino (S18/E01)", "A (1) (S18/E01)",
             "A (2) (S18/E01)", "A (2) (S18/E01) (Audiodeskription)"]  # ungeordnet wie vom ZDF
    p, = series.analyze([(n, ep(n, n, "Berg")) for n in names])
    assert p.job_ids == ["A (1) (S18/E01)", "A (2) (S18/E01) (Audiodeskription)", "B (1) (S18/E02)", "B (2) (S18/E02)"]
    assert {i.job_id for i in p.duplicates} == {"A - Bergkino (S18/E01)", "A (2) (S18/E01)"}
    assert not p.missing and any("am Stück und in Teilen" in w for w in p.warnings)
    # nur ein Teil vorhanden: die Folge am Stück gewinnt, sonst Warnung
    p, = series.analyze([(n, ep(n, n, "Berg")) for n in ("A (2) (S1/E01)", "A (S1/E01)", "B (1) (S1/E02)")])
    assert p.job_ids == ["A (S1/E01)", "B (1) (S1/E02)"]
    assert any("nur Teil 1" in w for w in p.warnings)


def test_analyze_seasons_split_or_joined():
    cands = [("a", ep("a", "X S01E01", "X")), ("b", ep("b", "X S01E02", "X")),
             ("c", ep("c", "X S02E01", "X")), ("d", ep("d", "X S02E02", "X"))]
    assert [p.title for p in series.analyze(cands, split_seasons=True)] == ["X – Staffel 1", "X – Staffel 2"]
    joined = series.analyze(cands, split_seasons=False)
    assert len(joined) == 1 and joined[0].title == "X"
    # bis 0.4.1 galten S01E01 und S02E01 als doppelt, die erste Staffel fiel weg
    assert joined[0].job_ids == ["a", "b", "c", "d"] and not joined[0].duplicates


def test_one_book_orders_selection():
    names = ["B (S1/E02)", "A (S1/E01) (Audiodeskription)", "A (S1/E01)"]
    title, eps, left = series.one_book([ep(n, n, "X") for n in names])
    assert title == "X – Staffel 1" and [e.id for e in left] == ["A (S1/E01)"]
    assert [e.id for e in eps] == ["A (S1/E01) (Audiodeskription)", "B (S1/E02)"]
    # keine Serie: nichts geht verloren, Reihenfolge nach Sendedatum
    title, eps, left = series.one_book([ep("b", "Der Schrei", "Tatort", ts=2), ep("a", "Die Welle", "Tatort", ts=1)])
    assert [e.id for e in eps] == ["a", "b"] and not left and title == "Tatort"


def test_analyze_duplicates_gaps_and_unnumbered():
    cands = [
        ("n2", ep("n2", "Krimi: Der Fall (2/4)", "Krimi", ts=20)),
        ("h2", ep("h2", "Krimi: Der Fall (2/4) (Hörfassung)", "Krimi", ts=21)),
        ("n1", ep("n1", "Krimi: Der Fall (1/4)", "Krimi", ts=10)),
        ("x", ep("x", "Krimi: Der Fall", "Krimi", ts=99)),          # ähnlicher Titel, keine Nummer
        ("o", ep("o", "Krimi: Ganz etwas anderes", "Krimi", ts=5)),  # gehört nicht dazu
    ]
    p = series.analyze(cands)[0]
    assert p.job_ids == ["n1", "h2", "x"]            # Hörfassung bevorzugt, ohne Nummer ans Ende
    assert [d.job_id for d in p.duplicates] == ["n2"]
    assert p.missing == [3, 4]
    assert any("2-mal" in w for w in p.warnings) and any("fehlen" in w for w in p.warnings)


def test_analyze_similar_titles_without_numbers():
    cands = [("a", ep("a", "Die große Reise", "Doku", ts=1)), ("b", ep("b", "Die große Reise!", "Doku", ts=2)),
             ("c", ep("c", "Völlig anders", "Doku", ts=3))]
    p = series.analyze(cands)
    assert len(p) == 1 and set(p[0].job_ids) == {"a", "b"}


# -- Store: Serien übernehmen, Verschieben, Rückgängig --------------------------

def _store(tmp_path):
    st = QueueStore(tmp_path)
    for i, t in [(3, "Lesch: C (S2026/E03)"), (1, "Lesch: A (S2026/E01)"), (2, "Lesch: B (S2026/E02)")]:
        st.add_group(t, [ep(f"id{i}", t, "Lesch", ts=i)])
    st.add_group("Einzeln", [ep("solo", "Tatort: Solo", "Tatort")])
    return st


def test_apply_series_and_undo(tmp_path: Path):
    st = _store(tmp_path)
    props = series.analyze(st.series_candidates())
    assert st.apply_series(props) == 1
    assert [g.title for g in st.groups] == ["Lesch – Staffel 2026", "Einzeln"]
    assert [j.episode.id for j in st.groups[0].jobs] == ["id1", "id2", "id3"]
    ok, _ = st.undo()
    assert ok and [len(g.jobs) for g in st.groups] == [1, 1, 1, 1]
    assert [g.jobs[0].episode.id for g in st.groups] == ["id3", "id1", "id2", "solo"]
    assert st.undo()[0] is False  # Stapel leer


def test_undo_keeps_progress_and_restores_removed(tmp_path: Path):
    st = _store(tmp_path)
    st.groups[0].jobs[0].state = EpisodeState.READY  # Fortschritt
    st.remove_jobs([st.groups[1].jobs[0].job_id])
    assert len(st.groups) == 3
    st.undo()
    assert len(st.groups) == 4
    assert st.groups[0].jobs[0].state == EpisodeState.READY      # Fortschritt erhalten
    assert st.groups[1].jobs[0].state == EpisodeState.PENDING    # Entfernte kommt neu zurück


def test_undo_blocked_by_active_group(tmp_path: Path):
    st = _store(tmp_path)
    st.merge_jobs([g.jobs[0].job_id for g in st.groups[:2]])
    st.groups[0].jobs[0].state = EpisodeState.DOWNLOADING
    ok, msg = st.undo()
    assert not ok and "gerade bearbeitet" in msg


def test_move_operations(tmp_path: Path):
    st = _store(tmp_path)
    merged = st.merge_jobs([g.jobs[0].job_id for g in st.groups[:3]], "Serie")
    ids = [j.job_id for j in merged.jobs]
    assert st.move_job_to(ids[2], merged.id, 0)                       # innerhalb umsortieren
    assert [j.job_id for j in st.groups[0].jobs] == [ids[2], ids[0], ids[1]]
    assert st.move_job_to_new_group(ids[0], 2)                        # herausziehen ans Ende
    assert [len(g.jobs) for g in st.groups] == [2, 1, 1]
    solo = st.groups[1]
    assert st.move_job_to(solo.jobs[0].job_id, st.groups[0].id, 1)    # in anderes Hörbuch
    assert [len(g.jobs) for g in st.groups] == [3, 1]
    assert st.move_group_to(st.groups[1].id, 0)
    st.groups[0].state = GroupState.DONE
    assert not st.move_job_to(st.groups[1].jobs[0].job_id, st.groups[0].id, 0)  # fertige gesperrt


# -- GUI: Drop-Logik und Vorschau-Dialog -------------------------------------

def test_queue_handle_drop(qapp, tmp_path: Path):
    from tv2m4b.gui.queue_tab import QueueTab

    st = _store(tmp_path)
    tab = QueueTab(st)
    g = [x.id for x in st.groups]
    j = [x.jobs[0].job_id for x in st.groups]
    assert tab.handle_drop(("j", g[1], j[1]), ("g", g[0]), "on")                 # Folge auf Hörbuch → hinein
    assert [x.job_id for x in st.groups[0].jobs] == [j[0], j[1]]
    assert tab.handle_drop(("j", g[0], j[1]), ("j", g[0], j[0]), "above")       # davor einsortieren
    assert [x.job_id for x in st.groups[0].jobs] == [j[1], j[0]]
    assert tab.handle_drop(("g", st.groups[-1].id), ("g", st.groups[0].id), "above")  # Hörbuch nach oben
    assert st.groups[0].title == "Einzeln"
    assert tab.handle_drop(("j", st.groups[1].id, j[0]), (), "end")              # ins Leere → eigenes Hörbuch
    assert st.groups[-1].jobs[0].job_id == j[0]
    assert tab.tree.headerItem().text(1) == "Folge"
    assert tab.undo_btn.isEnabled()


def test_series_dialog(qapp, tmp_path: Path):
    from tv2m4b.gui.series_dialog import SeriesDialog

    st = _store(tmp_path)
    dlg = SeriesDialog(st, None)
    assert dlg.tree.topLevelItemCount() == 1
    top = dlg.tree.topLevelItem(0)
    assert [top.child(i).text(1) for i in range(top.childCount())] == ["S2026·E1", "S2026·E2", "S2026·E3"]
    top.setText(0, "Lesch komplett")
    assert [p.title for p in dlg.accepted_proposals()] == ["Lesch komplett"]
    top.setCheckState(0, Qt.CheckState.Unchecked)
    assert dlg.accepted_proposals() == []


def test_gaps_only_between_without_total():
    cands = [("a", ep("a", "Z (S2026/E09)", "Z")), ("b", ep("b", "Z (S2026/E11)", "Z")),
             ("c", ep("c", "Z (S2026/E12)", "Z"))]
    assert series.analyze(cands)[0].missing == [10]
    cands = [("a", ep("a", "Z (S2026/E10)", "Z")), ("b", ep("b", "Z (S2026/E11)", "Z"))]
    assert series.analyze(cands)[0].missing == []


# -- Serienname statt Rubrik (Fehlerbericht: „Doku-&-Reportage_2026-…m4b“) ------------

def _doku(n):
    return ep(f"p{n}", f"Pornokönig - Aufstieg und Fall des Ron Jeremy. Folge {n}", topic="Doku & Reportage",
              ts=n, channel="SWR")


def test_series_name_from_titles_not_topic():
    assert series.series_name([_doku(1), _doku(2)]) == "Pornokönig - Aufstieg und Fall des Ron Jeremy"
    # verschiedene Folgentitel → Rubrik ist der Serienname
    lesch = [ep("a", "Lesch: Krank durch Krach (S2026/E11)", "Lesch"), ep("b", "Lesch: Hitze (S2026/E10)", "Lesch")]
    assert series.series_name(lesch) == "Lesch"
    # gemeinsamer Anfang an Wortgrenze
    teile = [ep("x", "Die große Flut – Die Warnung (1/3)", "Doku"), ep("y", "Die große Flut – Der Damm (2/3)", "Doku")]
    assert series.series_name(teile) == "Die große Flut"
    assert [p.title for p in series.analyze([("1", _doku(1)), ("2", _doku(2))])] == [
        "Pornokönig - Aufstieg und Fall des Ron Jeremy"]


def test_series_title_and_filename_when_group_title_is_topic(tmp_path: Path):
    from tv2m4b.models import EpisodeJob, QueueGroup
    from tv2m4b.naming import build_stem
    from tv2m4b.pipeline import Pipeline

    eps = [_doku(1), _doku(2)]
    g = QueueGroup(title="Doku & Reportage", jobs=[EpisodeJob(e) for e in eps])
    title = Pipeline.series_title(g)
    assert title == "Pornokönig - Aufstieg und Fall des Ron Jeremy"
    assert build_stem("Doku & Reportage", title) == "Doku-&-Reportage_Pornokönig-Aufstieg-und-Fall-des-Ron-Jeremy"
    # vom Benutzer gewählter Titel bleibt unverändert
    assert Pipeline.series_title(QueueGroup(title="Ron Jeremy", jobs=g.jobs)) == "Ron Jeremy"
    # kein gemeinsamer Titel → Folgenbereich anhängen statt leerem Namen
    diff = [ep("a", "Alpha (1/2)", "Doku & Reportage"), ep("b", "Beta (2/2)", "Doku & Reportage")]
    t = Pipeline.series_title(QueueGroup(title="Doku & Reportage", jobs=[EpisodeJob(e) for e in diff]))
    assert t == "Doku & Reportage – Folgen 1–2"
    # Standardtitel beim Zusammenführen ohne Eingabe
    st = QueueStore(tmp_path)
    st.add_group("a", [eps[0]])
    st.add_group("b", [eps[1]])
    assert st.merge_jobs([x.jobs[0].job_id for x in st.groups]).title == title
