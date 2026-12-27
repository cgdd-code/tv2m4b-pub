"""Abgleich mit Audiobookshelf (``abs_sync``, seit 0.2.15) gegen einen nachgebauten Server.

Der Nachbau verhält sich bei den entscheidenden Punkten wie ABS v2.37.2 (Quellcode und
Machbarkeitstest gegen einen echten Server):

* ``POST /api/upload`` legt ``Autor/Serie/Titel`` an und **ersetzt** eine gleichnamige Datei
  (gleiche Item-ID); ein **neues** Hörbuch erscheint erst nach dem Einlesen der Bibliothek.
* Erst ``POST /api/items/:id/scan`` übernimmt die neue Dateigröße; Titel, Kapitel und Cover
  bleiben dabei, wie sie in ABS waren – sie kommen nur per API.
"""

import email.parser
import email.policy
import json
import os
import threading
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tv2m4b import abs_sync  # noqa: E402
from tv2m4b.abs_api import AbsClient, AbsError  # noqa: E402
from tv2m4b.release_state import ReleaseStore  # noqa: E402

from test_editing import chapter_image  # noqa: E402  (tests/ liegt im Suchpfad)

URL = "http://abs.test"
KEY = "KEY"


class FakeLibrary:
    def __init__(self, strict_upload: bool = False):
        self.strict = strict_upload  # Regeln ab ABS v2.39: ersetzen nur mit overwrite=true
        self.overwrites: list[str | None] = []  # Feld ``overwrite`` je Upload
        self.items: dict[str, dict] = {}  # id → Hörbuch
        self.pending: dict[str, int] = {}  # neu hochgeladen, noch nicht eingelesen: relPath → Größe
        self.calls: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.progress: dict[str, float] = {}  # Hörfortschritt je Item-ID
        self.n = 0

    def add(self, rel_path: str, size: int = 10, is_file: bool = False) -> str:
        self.n += 1
        iid = f"li{self.n}"
        self.items[iid] = {"id": iid, "libraryId": "lib", "folderId": "fo", "relPath": rel_path, "isFile": is_file,
                           "size": size, "media": {"metadata": {"title": rel_path.split("/")[-1]}, "chapters": [],
                                                   "duration": 90.0}, "_cover": None}
        return iid

    def handler(self, req: httpx.Request) -> httpx.Response:
        path, method = req.url.path, req.method
        self.calls.append((method, path))
        if req.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401)
        if path == "/status":
            return httpx.Response(200, json={"app": "audiobookshelf", "serverVersion": "3.0.0" if self.strict else "2.37.2"})
        if path == "/api/libraries/lib/items":
            return httpx.Response(200, json={"results": [{k: v for k, v in it.items() if not k.startswith("_")}
                                                         for it in self.items.values()]})
        if path == "/api/libraries/lib/scan":
            for rel, size in self.pending.items():
                iid = self.add(rel, size)
                self.items[iid]["media"]["chapters"] = [{"id": 0, "start": 0, "end": 40.0, "title": "aus Datei 1"},
                                                        {"id": 1, "start": 40.0, "end": 90.5, "title": "aus Datei 2"}]
                self.items[iid]["media"]["duration"] = 90.5
            self.pending.clear()
            return httpx.Response(200)
        if path == "/api/upload":
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                b"Content-Type: " + req.headers["content-type"].encode() + b"\r\n\r\n" + req.read())
            fields, size = {}, 0
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if part.get_filename():
                    size = len(part.get_payload(decode=True))
                else:
                    fields[name] = part.get_content().strip()
            assert fields["library"] == "lib" and fields["folder"] == "fo"
            rel = "/".join(abs_sync.sanitize(fields[k]) for k in ("author", "series", "title") if fields.get(k))
            existing = next((it for it in self.items.values() if it["relPath"] == rel), None)
            self.overwrites.append(fields.get("overwrite"))
            if self.strict and existing and fields.get("overwrite") != "true":
                return httpx.Response(409, json={"code": "UPLOAD_PATH_EXISTS", "error": "File already exists"})
            if existing:
                existing["_new_size"] = size  # Datei ersetzt; ABS kennt die neue Größe erst nach dem Einlesen
            else:
                self.pending[rel] = size
            return httpx.Response(200)
        parts = path.split("/")
        if len(parts) >= 4 and parts[2] == "items":
            it = self.items.get(parts[3])
            if it is None:
                return httpx.Response(404)
            if method == "GET" and len(parts) == 4:
                return httpx.Response(200, json={k: v for k, v in it.items() if not k.startswith("_")})
            if method == "DELETE":
                assert req.url.params.get("hard") == "1"
                self.deleted.append(it["id"])
                del self.items[it["id"]]
                return httpx.Response(200)
            if path.endswith("/scan"):
                if "_new_size" in it:
                    it["size"] = it.pop("_new_size")
                    return httpx.Response(200, json={"result": "UPDATED"})
                return httpx.Response(200, json={"result": "UPTODATE"})
            if path.endswith("/media"):
                it["media"]["metadata"] = json.loads(req.content)["metadata"]
                return httpx.Response(200, json={})
            if path.endswith("/chapters"):
                it["media"]["chapters"] = json.loads(req.content)["chapters"]
                return httpx.Response(200, json={"success": True})
            if path.endswith("/cover"):
                it["_cover"] = req.read()
                return httpx.Response(200, json={"success": True})
        return httpx.Response(404)


@pytest.fixture(params=[False, True], ids=["v2.37", "v3"])
def server(monkeypatch, request):
    """Alle Abgleich-Tests laufen gegen das alte und das neue Upload-Verhalten (ab v2.39)."""
    srv = FakeLibrary(strict_upload=request.param)
    monkeypatch.setattr(AbsClient, "transport", httpx.MockTransport(srv.handler))
    return srv


@pytest.fixture
def archive(m4b_file: Path, tmp_path: Path) -> Path:
    """Archiv mit zwei echten tv2m4b-Dateien (Tags wie von tv2m4b, Kapitel mit Bildern, Cover)."""
    from mutagen.mp4 import MP4, MP4Cover

    from tv2m4b.mp4chapters import Chapter, write_chapters

    arc = tmp_path / "archiv"
    arc.mkdir()
    for name, title in (("Doku_Teil-A_tv2m4b.m4b", "Der Eroberer - Mythos (S01/E02)"),
                        ("Doku_Teil-B_tv2m4b.m4b", "Mythos – Staffel 1 – Folgen 1–3")):
        f = arc / name
        write_chapters(m4b_file, f, [Chapter(0, "Anfang", chapter_image("red")),
                                     Chapter(40, "Mitte: Teil 2", chapter_image("green"))])
        m = MP4(f)
        m.add_tags() if m.tags is None else None
        m.tags.update({"©nam": [title], "©ART": ["ZDFinfo"], "©grp": ["Mythos: Alexander"], "©gen": ["Hörbuch"],
                       "©day": ["2026-10-13"], "ldes": ["Lange Beschreibung"], "desc": ["kurz"],
                       "covr": [MP4Cover(chapter_image("blue"), MP4Cover.FORMAT_JPEG)]})
        m.save()
    return arc


def files(arc: Path) -> list[Path]:
    return sorted(arc.glob("*.m4b"))


# -- reine Logik ------------------------------------------------------------------

def test_sanitize_and_paths_like_abs():
    assert abs_sync.sanitize("Mythos: Alexander") == "Mythos - Alexander"  # erster Doppelpunkt wie ABS
    assert abs_sync.sanitize('a/b?c*d|e"f<g>h\\i') == "abcdefghi"
    assert abs_sync.sanitize("Titel. ") == "Titel" and abs_sync.sanitize("a   b") == "a b"
    assert abs_sync.rel_path(("ZDFinfo", "Mythos: Alexander", "Doku_A")) == "ZDFinfo/Mythos - Alexander/Doku_A"
    assert abs_sync.rel_path((None, None, "Doku_A")) == "Doku_A"
    assert abs_sync.parts_from_rel_path("a/b/c") == ("a", "b", "c")
    assert abs_sync.parts_from_rel_path("a/c") == ("a", None, "c")
    assert abs_sync.parts_from_rel_path("c") == (None, None, "c")
    assert abs_sync.parts_from_rel_path("a/b/c/d") is None


def test_sequence_and_metadata(archive: Path):
    assert abs_sync.sequence_of("Der Eroberer (S01/E02)") == "2"
    assert abs_sync.sequence_of("Mythos – Staffel 1 – Folgen 1–3") == "1-3"
    assert abs_sync.sequence_of("Pornokönig – Aufstieg und Fall") == ""
    meta = abs_sync.read_meta(files(archive)[0])
    assert (meta.title, meta.author, meta.series, meta.sequence, meta.year) == (
        "Der Eroberer - Mythos (S01/E02)", "ZDFinfo", "Mythos: Alexander", "2", "2026")
    assert [t for _, t in meta.chapters] == ["Anfang", "Mitte: Teil 2"] and meta.cover
    md = meta.abs_metadata()
    assert md["authors"] == [{"name": "ZDFinfo"}] and md["series"] == [{"name": "Mythos: Alexander", "sequence": "2"}]
    assert md["description"] == "Lange Beschreibung" and md["language"] == "de" and "subtitle" not in md
    # Kapitel: Zeiten von ABS, wenn die Anzahl passt – sonst eigene, Ende = ABS-Dauer
    srv_ch = [{"start": 0, "end": 40.01}, {"start": 40.01, "end": 90.4}]
    assert abs_sync.abs_chapters(meta, srv_ch, 90.4) == [
        {"id": 0, "start": 0, "end": 40.01, "title": "Anfang"}, {"id": 1, "start": 40.01, "end": 90.4,
                                                                  "title": "Mitte: Teil 2"}]
    assert abs_sync.abs_chapters(meta, [], 90.4)[-1] == {"id": 1, "start": 40.0, "end": 90.4, "title": "Mitte: Teil 2"}


def test_build_plan_cases(archive: Path):
    a, b = files(archive)
    metas = {f.name: abs_sync.read_meta(f) for f in (a, b)}
    st = a.stat()
    # ohne Abgleich
    plan = abs_sync.build_plan([a, b], {a.name}, {}, None)
    assert [p.action for p in plan] == ["unknown", "not_released"]
    items = [{"id": "x1", "relPath": "ZDFinfo/Mythos - Alexander/Doku_Teil-A_tv2m4b", "size": st.st_size},
             {"id": "x2", "relPath": "Anderes/Hörbuch", "size": 5}]
    # vorhanden, aber nie von tv2m4b abgeglichen → übernehmen (update); x2 nur auf dem Server
    plan = abs_sync.build_plan([a, b], {a.name, b.name}, {}, items, metas)
    by = {p.name: p for p in plan}
    assert by[a.name].action == "update" and "übernommen" in by[a.name].reason
    assert by[b.name].action == "new" and by["Anderes/Hörbuch"].action == "server_only"
    # abgeglichen und unverändert → aktuell; lokal geändert → update
    rec = {a.name: {"item_id": "x1", "size": st.st_size, "mtime": st.st_mtime, "server_size": st.st_size}}
    assert {p.name: p.action for p in abs_sync.build_plan([a], {a.name}, rec, items, metas)}[a.name] == "current"
    rec[a.name]["mtime"] -= 100
    assert {p.name: p.action for p in abs_sync.build_plan([a], {a.name}, rec, items, metas)}[a.name] == "update"
    # auf dem Server verändert (andere Größe als nach dem Abgleich)
    rec[a.name]["mtime"] = st.st_mtime
    items[0]["size"] = 1
    p = abs_sync.build_plan([a], {a.name}, rec, items, metas)[0]
    assert p.action == "update" and p.reason == "auf dem Server verändert"
    # per ID wiedererkannt, obwohl Autor/Thema inzwischen anders (anderer Ordner) → update in den alten Ordner
    items = [{"id": "x1", "relPath": "Alt/Ordner/Doku_Teil-A_tv2m4b", "size": st.st_size}]
    rec[a.name]["mtime"] -= 100
    assert abs_sync.build_plan([a], {a.name}, rec, items, metas)[0].action == "update"
    # nicht an Ort und Stelle ersetzbar → recreate
    for item in ({"id": "x1", "relPath": "a/b/c/Doku_Teil-A_tv2m4b", "size": 1},
                 {"id": "x1", "relPath": "Doku_Teil-A_tv2m4b.m4b", "isFile": True, "size": 1}):
        assert abs_sync.build_plan([a], {a.name}, rec, [item], metas)[0].action == "recreate"
    # nicht freigegeben, aber auf dem Server → Hinweis, keine Aktion
    p = abs_sync.build_plan([a], set(), rec, [{"id": "x1", "relPath": "x/Doku_Teil-A_tv2m4b", "size": 1}], metas)[0]
    assert p.action == "not_released" and "Server" in p.reason


# -- Ausführen gegen den Nachbau ----------------------------------------------------

def test_execute_new_update_and_keep_identity(server: FakeLibrary, archive: Path):
    a, b = files(archive)
    store = ReleaseStore(archive)
    store.set_released([a.name, b.name], "abs", True)
    metas = {f.name: abs_sync.read_meta(f) for f in (a, b)}
    reports = []
    with AbsClient.connect(URL, KEY) as c:
        plan = abs_sync.build_plan([a, b], {a.name, b.name}, {}, c.library_items("lib"), metas)
        assert [p.action for p in plan] == ["new", "new"]
        res = abs_sync.execute(c, "lib", "fo", plan, store, set(), lambda f, t: reports.append((f, t)),
                               sleep=lambda s: None)
    assert res.errors == [] and res.done == [a.name, b.name]
    assert ("POST", "/api/libraries/lib/scan") in server.calls  # neues Hörbuch: Bibliothek eingelesen
    item = next(it for it in server.items.values() if it["relPath"].endswith("Doku_Teil-A_tv2m4b"))
    assert item["relPath"] == "ZDFinfo/Mythos - Alexander/Doku_Teil-A_tv2m4b" and item["size"] == a.stat().st_size
    md = item["media"]["metadata"]
    assert md["title"] == "Der Eroberer - Mythos (S01/E02)" and md["series"] == [{"name": "Mythos: Alexander",
                                                                                     "sequence": "2"}]
    # Kapitel: Zeiten von ABS (aus der Datei), Titel von tv2m4b; Cover hochgeladen
    assert [(c["start"], c["end"], c["title"]) for c in item["media"]["chapters"]] == [
        (0, 40.0, "Anfang"), (40.0, 90.5, "Mitte: Teil 2")]
    assert item["_cover"] and b"image/jpeg" in item["_cover"]
    rec = ReleaseStore(archive).record(a.name, "abs")
    assert rec["item_id"] == item["id"] and rec["size"] == a.stat().st_size and rec["rel_path"] == item["relPath"]
    assert reports and reports[-1][0] <= 1.0
    # zweiter Abgleich: alles aktuell
    store = ReleaseStore(archive)
    with AbsClient.connect(URL, KEY) as c:
        records = {f.name: store.record(f.name, "abs") for f in (a, b)}
        plan = abs_sync.build_plan([a, b], {a.name, b.name}, records, c.library_items("lib"), metas)
    assert [p.action for p in plan] == ["current", "current"]

    # Datei lokal ändern (Metadaten bearbeitet) → ersetzen an Ort und Stelle, gleiche ID, kein Löschen
    from mutagen.mp4 import MP4

    m = MP4(a)
    m.tags["©nam"] = ["Neuer Titel (S01/E02)"]
    m.tags["©cmt"] = ["x" * 50_000]  # Datei wird größer
    m.save()
    old_id = item["id"]
    server.progress[old_id] = 1234.5
    metas[a.name] = abs_sync.read_meta(a)
    with AbsClient.connect(URL, KEY) as c:
        records = {f.name: store.record(f.name, "abs") for f in (a, b)}
        plan = abs_sync.build_plan([a, b], {a.name, b.name}, records, c.library_items("lib"), metas)
        assert [p.action for p in plan] == ["update", "current"]
        res = abs_sync.execute(c, "lib", "fo", plan, store, set(), sleep=lambda s: None)
    assert res.done == [a.name] and not server.deleted
    assert server.overwrites == [None, None, "true"]  # nur beim Ersetzen, nie bei neuen Hörbüchern
    item = server.items[old_id]  # dasselbe Hörbuch
    assert item["size"] == a.stat().st_size and item["media"]["metadata"]["title"] == "Neuer Titel (S01/E02)"
    assert server.progress[old_id] == 1234.5 and ("POST", f"/api/items/{old_id}/scan") in server.calls


def test_execute_recreate_only_when_approved(server: FakeLibrary, archive: Path):
    a = files(archive)[0]
    deep = server.add("tief/drin/noch/Doku_Teil-A_tv2m4b", size=1)
    store = ReleaseStore(archive)
    store.set_released([a.name], "abs", True)
    metas = {a.name: abs_sync.read_meta(a)}
    with AbsClient.connect(URL, KEY) as c:
        plan = abs_sync.build_plan([a], {a.name}, {}, c.library_items("lib"), metas)
        assert plan[0].action == "recreate"
        res = abs_sync.execute(c, "lib", "fo", plan, store, set(), sleep=lambda s: None)  # nicht freigegeben
        assert res.done == [] and not server.deleted and deep in server.items
        res = abs_sync.execute(c, "lib", "fo", plan, store, {a.name}, sleep=lambda s: None)
    assert res.done == [a.name] and server.deleted == [deep] and deep not in server.items
    assert ReleaseStore(archive).record(a.name, "abs")["rel_path"] == "ZDFinfo/Mythos - Alexander/Doku_Teil-A_tv2m4b"


def test_execute_errors_and_cancel(server: FakeLibrary, archive: Path, monkeypatch):
    a, b = files(archive)
    store = ReleaseStore(archive)
    plan = abs_sync.build_plan([a, b], {a.name, b.name}, {}, [], {f.name: abs_sync.read_meta(f) for f in (a, b)})
    # Abbrechen vor dem Start: nichts passiert
    cancel = threading.Event()
    cancel.set()
    with AbsClient.connect(URL, KEY) as c:
        assert abs_sync.execute(c, "lib", "fo", plan, store, set(), cancel=cancel).done == []
    # Server übernimmt das neue Hörbuch nie → verständlicher Fehler, nächstes wird trotzdem versucht
    monkeypatch.setattr(FakeLibrary, "handler", _never_scans(FakeLibrary.handler))
    monkeypatch.setattr(AbsClient, "transport", httpx.MockTransport(server.handler))
    clock = iter(range(0, 10_000, 50))
    monkeypatch.setattr(abs_sync.time, "monotonic", lambda: next(clock))
    with AbsClient.connect(URL, KEY) as c:
        res = abs_sync.execute(c, "lib", "fo", plan, store, set(), sleep=lambda s: None)
    assert res.done == [] and len(res.errors) == 2 and "noch nicht eingelesen" in res.errors[0]


def _never_scans(handler):
    def wrapped(self, req):
        if req.url.path == "/api/libraries/lib/scan":
            self.calls.append(("POST", req.url.path))
            return httpx.Response(200)  # Scan „läuft“, findet aber nichts
        return handler(self, req)
    return wrapped


def test_upload_progress_and_cancel(server: FakeLibrary, archive: Path):
    a = files(archive)[0]
    seen = []
    with AbsClient.connect(URL, KEY) as c:
        c.upload("lib", "fo", a, "ZDFinfo", None, a.stem, progress=seen.append)
        assert seen and seen[-1] == 1.0
        cancel = threading.Event()
        cancel.set()
        with pytest.raises(AbsError):
            c.upload("lib", "fo", a, "ZDFinfo", None, a.stem, cancel=cancel)


# -- Reiter ---------------------------------------------------------------------------

def test_abs_tab_compare_and_transfer(server: FakeLibrary, archive: Path, tmp_path: Path, monkeypatch):
    import time

    from PySide6.QtWidgets import QApplication

    from tv2m4b.config import Settings, set_abs_key
    from tv2m4b.gui import abs_tab
    from tv2m4b.gui.abs_tab import C_NAME, C_STATE, AbsTab

    app = QApplication.instance() or QApplication([])

    def wait(cond, timeout=10.0):
        end = time.time() + timeout
        while time.time() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    a, b = files(archive)
    s = Settings(base=tmp_path)
    s.archive_dir = str(archive)
    s.abs_use_keyring = False
    s.abs_url, s.abs_user, s.abs_library_id, s.abs_folder_id = URL, "ich", "lib", "fo"
    set_abs_key(s, KEY)
    deep = server.add("tief/drin/noch/Doku_Teil-B_tv2m4b", size=1)
    msgs = []
    monkeypatch.setattr(abs_tab.QMessageBox, "information", staticmethod(lambda *x, **k: msgs.append(x[2])))
    monkeypatch.setattr(abs_tab.QMessageBox, "warning", staticmethod(lambda *x, **k: msgs.append("WARN " + x[2])))
    monkeypatch.setattr(abs_sync.time, "sleep", lambda s: None)
    tab = AbsTab(s)
    assert "noch nicht abgeglichen" in tab.summary.text() and tab.compare_btn.isEnabled()
    tab.transfer()  # nichts freigegeben → Hinweis, keine Verbindung
    assert msgs and "keine Hörbücher" in msgs[-1] and not server.calls
    ReleaseStore(archive).set_released([a.name, b.name], "abs", True)
    tab.compare()
    assert wait(lambda: tab._items is not None)
    states = {tab.table.item(r, C_NAME).text(): tab.table.item(r, C_STATE).text() for r in range(tab.table.rowCount())}
    assert states[a.name] == "neu – wird hochgeladen" and states[b.name].startswith("⚠️ nur durch Löschen")
    assert "1 nur durch Löschen und neu Anlegen" in tab.summary.text()

    # Übertragen: „Löschen und neu anlegen“ wird abgefragt – hier nicht zugelassen
    asked = []

    class NoApproval:
        def __init__(self, items, parent=None):
            asked.append([p.name for p in items])

        def exec(self):
            return True

        def approved(self):
            return set()

    monkeypatch.setattr(abs_tab, "RecreateDialog", NoApproval)
    tab.transfer()
    assert wait(lambda: any("übertragen" in m for m in msgs))
    assert asked == [[b.name]] and deep in server.items and not server.deleted
    assert "1 Hörbuch/Hörbücher zu Audiobookshelf übertragen." in msgs[-1]
    states = {tab.table.item(r, C_NAME).text(): tab.table.item(r, C_STATE).text() for r in range(tab.table.rowCount())}
    assert states[a.name] == "✓ aktuell"
    tab.close()


def test_upload_conflict_messages(server: FakeLibrary, archive: Path):
    """Ab v2.39 lehnt ABS einen Upload auf eine vorhandene Datei ohne ``overwrite`` ab – verständliche Meldung."""
    if not server.strict:
        pytest.skip("nur ab v2.39")
    a = files(archive)[0]
    server.add(f"ZDFinfo/{a.stem}")
    with AbsClient.connect(URL, KEY) as c:
        with pytest.raises(AbsError, match="schon eine Datei.*neu abgleichen"):
            c.upload("lib", "fo", a, "ZDFinfo", None, a.stem)
        c.upload("lib", "fo", a, "ZDFinfo", None, a.stem, overwrite=True)
