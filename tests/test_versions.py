"""Gemischte Fassungen: Hörfassung ↔ Normalfassung finden, tauschen und nachfragen (0.5.1)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from tv2m4b.models import Episode  # noqa: E402
from tv2m4b.mvw_api import SearchResult  # noqa: E402
from tv2m4b.versions import counterpart, find, is_mixed, swap  # noqa: E402

AD = " (Audiodeskription)"


def ep(i, title, topic="Das Traumschiff", duration=3500, **kw):
    return Episode(id=i, channel="ZDF", topic=topic, title=title, duration=duration, timestamp=1, **kw)


def season():
    """Wie „Das Traumschiff“, Staffel 1: Nur Folge 1 gibt es als Hörfassung."""
    return [ep("zdf:1", "Karibik (S01/E01)"), ep("zdf:1#ad", "Karibik (S01/E01)" + AD),
            ep("zdf:2", "Die Ausreißer (S01/E02)"), ep("zdf:3", "Liebe für Alice (S01/E03)")]


class Client:
    """Suche, die je Suchtext vorbereitete Treffer liefert (Exception = Ausfall)."""

    def __init__(self, answers=None, notes=()):
        self.answers, self.notes, self.asked = answers or {}, list(notes), []

    def search(self, p):
        self.asked.append(p.text)
        found = self.answers.get(p.text, [])
        if isinstance(found, Exception):
            raise found
        return SearchResult(found, len(found), 0, len(found), notes=self.notes, more=False)


def ids(eps):
    return [e.id for e in eps]


def test_swap_both_directions():
    n1, a1, n2, n3 = pool = season()
    chosen = [a1, n2, n3]
    assert is_mixed(chosen) and not is_mixed([n1, n2]) and not is_mixed([a1])
    assert swap(chosen, pool, False) == ([n1, n2, n3], [])
    assert swap(chosen, pool, True) == ([a1, n2, n3], [n2, n3])  # Reihenfolge bleibt, Fehlendes auch


def test_counterpart_by_title():
    """MediathekViewWeb und andere Sender: keine gemeinsame Kennung."""
    n = ep("x", "Das Traumschiff: Pfau im Korb (S01/E04)")
    good = ep("y", "Pfau im Korb (S01/E04) (Hörfassung)", duration=3550)
    assert counterpart(n, [good], True) is good and counterpart(good, [n], False) is n
    for wrong in (ep("y", "Pfau im Korb (S02/E04)" + AD), ep("y", "Pfau im Korb (S01/E04)" + AD, topic="Trailer"),
                  ep("y", "Pfau im Korb (S01/E04)" + AD, duration=600), ep("y", "Liebe (S01/E04)" + AD)):
        assert counterpart(n, [wrong], True) is None, wrong
    # Teile einer Folge nicht verwechseln
    one, two = ep("1", "Schmerz (1) (S18/E08)" + AD), ep("2", "Schmerz (2) (S18/E08)" + AD)
    assert counterpart(ep("n", "Schmerz (2) (S18/E08)"), [one, two], True) is two


def test_special_versions_are_not_normal():
    a = ep("a", "Nil (S39/E02)" + AD)
    special = [ep(str(n), f"Nil (S39/E02) ({v})") for n, v in
               enumerate(("Originalversion", "klare Sprache", "mit Gebärdensprache", "OV"))]
    assert counterpart(a, special, False) is None
    plain = ep("p", "Nil (S39/E02)")
    assert counterpart(a, [*special, plain], False) is plain


def test_find_asks_series_first_and_reports_failures():
    _, _, n2, n3 = season()
    a2, a3 = ep("2a", n2.title + AD), ep("3a", n3.title + AD)
    c = Client({"Das Traumschiff": [a2], "Liebe für Alice": [a3]})
    pool, problems = find(c, [n2, n3], True)
    assert c.asked == ["Das Traumschiff", "Liebe für Alice"] and not problems  # Folge 2 war schon dabei
    assert swap([n2, n3], pool, True) == ([a2, a3], [])
    c = Client({"Das Traumschiff": OSError("offline")}, notes=["ZDF: nicht erreichbar"])
    assert find(c, [n2, n3], True) == ([], ["offline", "ZDF: nicht erreichbar"])


# -- Suchreiter ---------------------------------------------------------------------

@pytest.fixture
def tab(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from tv2m4b.config import Settings
    from tv2m4b.gui import search_tab

    app = QApplication.instance() or QApplication([])
    t = search_tab.SearchTab(Settings(search_source="mvw"), set)
    t.app, t.client, t.added, t.questions, t.pending = app, Client(), [], [], []
    t.add_requested.connect(lambda eps, grp, title: t.added.append((ids(eps), grp, title)))
    # Suche erst laufen lassen, wenn der Test es will
    monkeypatch.setattr(search_tab, "run_in_background",
                        lambda f, ok, err, prog=None: t.pending.append(lambda: ok(f(lambda *_: None))))

    def answer(*labels):
        """Nächste Rückfragen mit diesen Knöpfen beantworten (``None`` = Esc)."""
        from PySide6.QtWidgets import QMessageBox

        todo = list(labels)

        def fake_exec(box):
            t.questions.append((box.text(), box.informativeText(), [b.text() for b in box.buttons()]))
            label = todo.pop(0)
            button = box.escapeButton() if label is None else next(b for b in box.buttons() if b.text() == label)
            button.click()

        monkeypatch.setattr(QMessageBox, "exec", fake_exec)

    t.answer = answer
    t._all = season()
    t._apply_view()
    t.model.set_checked([t._all[k] for k in (1, 2, 3)], True)
    return t


def test_normal_versions_come_from_hidden_duplicates(tab):
    tab.answer("Nur Normalfassungen")
    tab.book_btn.click()
    assert tab.questions[0][0] == "Die Auswahl mischt 1 Hörfassung und 2 Normalfassungen."
    assert set(tab.questions[0][2]) == {"Nur Hörfassungen", "Nur Normalfassungen", "Gemischt hinzufügen", "Abbrechen"}
    assert tab.added == [(["zdf:1", "zdf:2", "zdf:3"], True, "Das Traumschiff – Staffel 1")]
    assert not tab.pending and not tab.model.checked and "1 Folge(n) gegen die Normalfassung" in tab.notes.text()
    assert "ausgelassen" not in tab.notes.text()


def test_mixed_and_cancel(tab):
    tab.answer(None)
    tab.book_btn.click()
    assert not tab.added and len(tab.model.checked) == 3
    tab.answer("Gemischt hinzufügen")
    tab.book_btn.click()
    assert tab.added[0][0] == ["zdf:1#ad", "zdf:2", "zdf:3"]


def test_uniform_selection_is_not_questioned(tab):
    tab.answer()  # jede Rückfrage wäre ein Fehler
    tab.model.clear_checked()
    # Beide Fassungen von Folge 1 angehakt, sonst nichts Normales: einheitlich nach dem Aussortieren
    tab.model.set_checked([tab._all[0], tab._all[1]], True)
    tab.book_btn.click()
    assert not tab.questions and tab.added[0][0] == ["zdf:1#ad"]


@pytest.mark.parametrize("button, result", [
    ("Trotzdem hinzufügen", ["zdf:1#ad", "2a", "zdf:3"]), ("Nur die gefundenen (2)", ["zdf:1#ad", "2a"]), (None, None)])
def test_missing_versions_are_searched_then_asked(tab, button, result):
    tab.client = Client({"Das Traumschiff": [ep("2a", "Die Ausreißer (S01/E02)" + AD)]}, notes=["ARD: nicht erreichbar"])
    tab.answer("Nur Hörfassungen", button)
    tab.book_btn.click()
    for b in (tab.book_btn, tab.add_btn, tab.clear_btn, tab.search_btn, tab.season_btn):
        assert not b.isEnabled()
    late = ep("neu", "Etwas anderes", topic="Doku")
    tab.model.set_checked([late], True)  # während der Suche angehakt
    assert not tab.book_btn.isEnabled()
    tab.pending.pop()()
    text, details, _ = tab.questions[1]
    assert text == "Für 1 von 3 Folgen wurde keine Hörfassung gefunden."
    assert "Liebe für Alice" in details and "ARD: nicht erreichbar" in details
    assert [a[0] for a in tab.added] == ([result] if result else [])
    assert set(tab.model.checked) == ({"neu"} if result else {"neu", "zdf:1#ad", "zdf:2", "zdf:3"})
    assert tab.search_btn.isEnabled() and tab.clear_btn.isEnabled()


def test_direct_search_keeps_next_page(tab, monkeypatch):
    """Die Zwischensuche darf „Weitere Treffer laden“ nicht durcheinanderbringen."""
    from dataclasses import replace

    from tv2m4b.providers import DirectClient

    tab.update_settings(replace(tab.settings, search_source="direkt"))
    tab.client._next = {"ZDF": "seite2"}
    used = []
    monkeypatch.setattr(DirectClient, "search", lambda self, p: used.append(self) or SearchResult([], 0, 0, 0))
    tab.answer("Nur Hörfassungen", None)
    tab.book_btn.click()
    tab.pending.pop()()
    assert used and all(c is not tab.client and c.http is tab.client.http for c in used)
    assert tab.client._next == {"ZDF": "seite2"}
