"""Häkchen-Auswahl in Suche und Warteliste sowie Mehrfachaktionen der Warteliste."""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tv2m4b.config import Settings  # noqa: E402
from tv2m4b.models import Episode, EpisodeState, GroupState  # noqa: E402
from tv2m4b.pipeline import QueueStore  # noqa: E402


def ep(i, topic="Serie"):
    return Episode(id=f"id{i}", channel="ARD", topic=topic, title=f"{topic}: Folge {i}", duration=600, timestamp=1000 + i)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# -- Store ---------------------------------------------------------------

def test_merge_jobs_across_groups(tmp_path: Path):
    st = QueueStore(tmp_path)
    a = st.add_group("A", [ep(1), ep(2)])
    b = st.add_group("B", [ep(3)])
    c = st.add_group("C", [ep(4)])
    ids = [a.jobs[1].job_id, b.jobs[0].job_id, c.jobs[0].job_id]
    new = st.merge_jobs(ids, "Meine Serie")
    assert new is not None and new.title == "Meine Serie"
    assert [j.episode.id for j in new.jobs] == ["id2", "id3", "id4"]
    # A behält Folge 1, B und C sind leer → verschwunden; neues Hörbuch steht an A's Stelle
    assert [g.title for g in st.groups] == ["Meine Serie", "A"]
    assert [j.episode.id for j in st.groups[1].jobs] == ["id1"]
    # Persistenz
    assert [g.title for g in QueueStore(tmp_path).groups] == ["Meine Serie", "A"]


def test_merge_jobs_noop_and_protection(tmp_path: Path):
    st = QueueStore(tmp_path)
    a = st.add_group("A", [ep(1), ep(2)])
    assert st.merge_jobs([j.job_id for j in a.jobs]) is None  # ist schon genau ein Hörbuch
    b = st.add_group("B", [ep(3)])
    b.state = GroupState.DONE
    assert st.merge_jobs([a.jobs[0].job_id, b.jobs[0].job_id]) is None  # fertige bleiben unangetastet
    a.jobs[0].state = EpisodeState.DOWNLOADING
    c = st.add_group("C", [ep(4)])
    assert st.merge_jobs([a.jobs[1].job_id, c.jobs[0].job_id]) is None  # A ist gerade aktiv


def test_split_and_remove_jobs(tmp_path: Path):
    st = QueueStore(tmp_path)
    a = st.add_group("A", [ep(1), ep(2), ep(3)])
    assert st.split_jobs([a.jobs[1].job_id]) == 1
    assert [len(g.jobs) for g in st.groups] == [2, 1]
    assert st.groups[1].title == "Serie: Folge 2"
    removed, skipped = st.remove_jobs([st.groups[0].jobs[0].job_id, st.groups[1].jobs[0].job_id])
    assert (removed, skipped) == (2, 0)
    assert [[j.episode.id for j in g.jobs] for g in st.groups] == [["id3"]]


# -- Suche -----------------------------------------------------------------

def test_search_checks_survive_new_search_and_are_added(qapp):
    from tv2m4b.gui.search_tab import SearchTab

    tab = SearchTab(Settings(), lambda: set())
    added = []
    tab.add_requested.connect(lambda eps, grp, title: added.append((eps, grp)))
    tab._all = [ep(i, "Tatort") for i in range(5)]
    tab._apply_view()
    m = tab.model
    m.setData(m.index(1, 0), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
    m.setData(m.index(3, 0), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
    assert "2 ausgewählt" in tab.checked_label.text()
    # neue Suche – Häkchen bleiben
    tab._all = [ep(i, "Polizeiruf") for i in range(10, 13)]
    tab._apply_view()
    m.setData(m.index(0, 0), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
    assert "3 ausgewählt" in tab.checked_label.text() and "2 aus früheren Suchen" in tab.checked_label.text()
    tab.add_checked()
    eps, as_group = added[0]
    assert as_group is False and len(eps) == 3
    assert [e.timestamp for e in eps] == sorted(e.timestamp for e in eps)  # chronologisch
    assert m.checked == {} and not tab.add_btn.isEnabled()  # nach dem Hinzufügen geleert


def test_search_clear_selection(qapp):
    from tv2m4b.gui.search_tab import SearchTab

    tab = SearchTab(Settings(), lambda: set())
    tab._all = [ep(i) for i in range(3)]
    tab._apply_view()
    tab.model.set_checked(tab.model.episodes, True)
    assert tab.model.data(tab.model.index(0, 0), Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    tab.clear_btn.click()
    assert tab.model.checked == {}


# -- Warteliste --------------------------------------------------------------

def test_queue_group_checkbox_checks_children_and_merge(qapp, tmp_path: Path, monkeypatch):
    from tv2m4b.gui import queue_tab

    st = QueueStore(tmp_path)
    st.add_group("A", [ep(1), ep(2)])
    st.add_group("B", [ep(3)])
    tab = queue_tab.QueueTab(st)
    a_item = tab.tree.topLevelItem(0)
    a_item.setCheckState(0, Qt.CheckState.Checked)  # Hörbuch anhaken → beide Sendungen
    assert len(tab._checked) == 2
    b_child = tab.tree.topLevelItem(1).child(0)
    b_child.setCheckState(0, Qt.CheckState.Checked)
    assert len(tab._checked) == 3 and tab.merge_btn.isEnabled()
    # Häkchen überstehen Neuaufbau
    tab.refresh()
    assert tab.tree.topLevelItem(0).checkState(0) == Qt.CheckState.Checked
    monkeypatch.setattr(queue_tab.QInputDialog, "getText", staticmethod(lambda *a, **k: ("Gesamt", True)))
    tab.merge(tab._checked_ids())
    assert [g.title for g in st.groups] == ["Gesamt"] and len(st.groups[0].jobs) == 3
    assert tab._checked == set()


def _entries(menu):
    """Menüeinträge als Liste (Text, aktiv?)."""
    return [(a.text(), a.isEnabled()) for a in menu.actions() if not a.isSeparator()]


def test_queue_context_menu_entries(qapp, tmp_path: Path):
    from tv2m4b.gui import queue_tab

    st = QueueStore(tmp_path)
    st.add_group("A", [ep(1), ep(2)])
    tab = queue_tab.QueueTab(st)
    tab.resize(800, 400)
    tab.show()
    qapp.processEvents()
    pos = tab.tree.visualItemRect(tab.tree.topLevelItem(0)).center()
    texts = dict(_entries(tab.build_context_menu(pos)))  # nichts angehakt → Hörbuch unter der Maus
    assert texts["Zu einem Hörbuch zusammenführen (dieses Hörbuch)"] is True
    for t in ("In Einzel-Hörbücher aufteilen (dieses Hörbuch)", "Entfernen (dieses Hörbuch)", "Umbenennen …",
              "Nach oben", "Nach unten", "Alle anhaken", "Keine anhaken", "Fertige ausblenden"):
        assert t in texts
    tab.set_checked([st.groups[0].jobs[0].job_id])
    assert ("Zu einem Hörbuch zusammenführen (1 angehakte)", False) in _entries(tab.build_context_menu(pos))


def test_search_context_menu_entries(qapp):
    from tv2m4b.gui import search_tab

    tab = search_tab.SearchTab(Settings(), lambda: set())
    tab.resize(1000, 600)
    tab._all = [ep(i) for i in range(3)]
    tab._apply_view()
    tab.show()
    qapp.processEvents()
    pos = tab.table.visualRect(tab.proxy.index(1, 3)).center()
    texts = [t for t, _ in _entries(tab.build_context_menu(pos))]
    assert "Anhaken (1)" in texts and "Sofort zur Warteliste hinzufügen (1)" in texts
    assert "Auswahl leeren (alle Suchen)" in texts
