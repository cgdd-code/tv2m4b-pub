"""Audiobookshelf: API-Hülle (Nachbau des Servers), Zertifikate (echter lokaler TLS-Server), Reiter (seit 0.2.13).

Der Schlüsselbund wird in allen Tests abgeschaltet (``abs_use_keyring = False``), damit
nichts im echten macOS-Schlüsselbund landet.
"""

import http.server
import json
import os
import shutil
import ssl
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tv2m4b import abs_api  # noqa: E402
from tv2m4b.abs_api import AbsClient, AbsError, CertificateChanged, Folder, Library, UntrustedCertificate  # noqa: E402
from tv2m4b.config import Settings, get_abs_key, load_settings  # noqa: E402

URL = "http://abs.test"


class FakeAbs:
    """Nachbau der benutzten ABS-Endpunkte (Verhalten wie im ABS-Quellcode v2.37.2)."""

    def __init__(self, admin: bool = True):
        self.admin = admin
        self.keys: dict[str, str] = {}  # Schlüssel-ID → Schlüssel
        self.libraries = [{"id": "lib1", "name": "Einzelne", "mediaType": "book",
                           "folders": [{"id": "fo1", "fullPath": "/hoer"}]},
                          {"id": "pod", "name": "Podcasts", "mediaType": "podcast",
                           "folders": [{"id": "fo2", "fullPath": "/podcasts"}]}]
        self.dirs = {"": ["/hoer", "/data", "/podcasts"], "/data": ["/data/medien"], "/data/medien": []}
        self.logged_out = []
        self.requests = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        path, auth = req.url.path, req.headers.get("authorization", "")
        self.requests.append((req.method, path))
        body = json.loads(req.content) if req.content else {}
        if path == "/status":
            return httpx.Response(200, json={"app": "audiobookshelf", "serverVersion": "2.37.2", "isInit": True,
                                             "authMethods": ["local"]})
        if path == "/login":
            if body != {"username": "ich", "password": "geheim"}:
                return httpx.Response(401, text="Unauthorized")
            assert req.headers.get("x-return-tokens") == "true"
            return httpx.Response(200, json={"user": {"id": "u1", "username": "ich", "type": "admin" if self.admin
                                                      else "user", "accessToken": "AT", "refreshToken": "RT"}})
        if path == "/logout":
            self.logged_out.append(req.headers.get("x-refresh-token"))
            return httpx.Response(200, json={})
        if path == "/api/api-keys" and req.method == "POST":
            assert auth == "Bearer AT" and body["userId"] == "u1" and "expiresIn" not in body
            kid = f"k{len(self.keys) + 1}"
            self.keys[kid] = f"KEY-{kid}"
            return httpx.Response(200, json={"apiKey": {"id": kid, "name": body["name"], "apiKey": self.keys[kid]}})
        # ab hier: nur mit gültigem API-Schlüssel
        if auth.removeprefix("Bearer ") not in self.keys.values():
            return httpx.Response(401, text="Unauthorized")
        if path.startswith("/api/api-keys/") and req.method == "DELETE":
            self.keys.pop(path.rsplit("/", 1)[1], None)
            return httpx.Response(200, json={})
        if path == "/api/libraries" and req.method == "GET":
            return httpx.Response(200, json={"libraries": self.libraries})
        if path == "/api/libraries" and req.method == "POST":
            folder = body["folders"][0]["fullPath"]
            if folder.count("/") == 1:  # wie der echte Server: oberste Ebene nicht beschreibbar
                return httpx.Response(400, text=f'Invalid request. Invalid folder directory "{folder}"')
            lib = {"id": f"lib{len(self.libraries) + 1}", "name": body["name"], "mediaType": body["mediaType"],
                   "folders": [{"id": "foN", "fullPath": body["folders"][0]["fullPath"]}]}
            self.libraries.append(lib)
            return httpx.Response(200, json=lib)
        if path == "/api/filesystem":
            p = req.url.params.get("path", "")
            return httpx.Response(200, json={"posix": True, "directories": [
                {"path": d, "dirname": d.rsplit("/", 1)[1], "level": 0} for d in self.dirs.get(p, [])]})
        return httpx.Response(404, text="Not found")


@pytest.fixture
def fake(monkeypatch):
    srv = FakeAbs()
    monkeypatch.setattr(AbsClient, "transport", httpx.MockTransport(srv.handler))
    return srv


# -- reine Hilfen --------------------------------------------------------------

def test_url_and_folder_helpers():
    assert abs_api.normalize_url(" abs.example.org:13378/ ") == "https://abs.example.org:13378"
    assert abs_api.normalize_url("http://10.0.0.5:13378") == "http://10.0.0.5:13378"
    assert abs_api.is_plain_http("http://x") and not abs_api.is_plain_http("x")
    libs = [Library("1", "Einzelne", "book", [Folder("f", "/hoer")])]
    assert abs_api.folder_conflicts("/hoer/tv2m4b", libs) == ["Einzelne (/hoer)"]  # liegt darin
    assert abs_api.folder_conflicts("/", libs) == ["Einzelne (/hoer)"]  # enthält sie
    assert abs_api.folder_conflicts("/hoerbuecher", libs) == []  # gleicher Anfang, anderer Ordner
    assert abs_api.same_or_inside(r"D:\Medien\TV", r"d:\medien", posix=False)
    assert abs_api.fingerprint(b"x").count(":") == 31


# -- API mit nachgebautem Server -------------------------------------------------

def test_login_creates_key_and_ends_session(fake):
    r = abs_api.login_and_create_key(URL, "ich", "geheim")
    assert r["key"] == "KEY-k1" and r["key_id"] == "k1" and r["username"] == "ich" and r["version"] == "2.37.2"
    assert fake.logged_out == ["RT"]  # Sitzung beendet, nur der Schlüssel bleibt
    with pytest.raises(AbsError, match="Passwort falsch"):
        abs_api.login_and_create_key(URL, "ich", "falsch")
    fake.admin = False
    with pytest.raises(AbsError, match="keine Admin-Rechte"):
        abs_api.login_and_create_key(URL, "ich", "geheim")
    assert fake.logged_out[-1] == "RT"  # auch im Fehlerfall abgemeldet


def test_client_libraries_dirs_create_and_errors(fake):
    with AbsClient.connect(URL, "KEY-x") as c:
        with pytest.raises(AbsError, match="keine Berechtigung"):
            c.libraries()
    key, _ = abs_api.login_and_create_key(URL, "ich", "geheim")["key"], None
    with AbsClient.connect(URL, key) as c:
        libs = c.libraries()
        assert [lb.name for lb in libs] == ["Einzelne", "Podcasts"] and libs[0].folders[0].path == "/hoer"
        assert c.directories("") == (["/data", "/hoer", "/podcasts"], True)
        assert c.directories("/data") == (["/data/medien"], True)
        lib = c.create_library("tv2m4b", "/data/tv2m4b")
        assert lib.name == "tv2m4b" and lib.folders[0].path == "/data/tv2m4b" and lib.media_type == "book"
        c.delete_api_key("k1")
        assert "k1" not in fake.keys


def test_not_an_abs_server(monkeypatch):
    monkeypatch.setattr(AbsClient, "transport", httpx.MockTransport(lambda r: httpx.Response(200, json={"x": 1})))
    with AbsClient.connect(URL) as c, pytest.raises(AbsError, match="kein Audiobookshelf"):
        c.status()


# -- Zertifikate (echter lokaler TLS-Server mit selbstsigniertem Zertifikat) ----------

def _self_signed(tmp: Path, name: str) -> tuple[Path, Path]:
    key, crt = tmp / f"{name}.key", tmp / f"{name}.crt"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt),
                    "-days", "2", "-subj", "/CN=localhost"], check=True, capture_output=True)
    return key, crt


@pytest.fixture
def tls_server(tmp_path):
    if not shutil.which("openssl"):
        pytest.skip("openssl fehlt")

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            data = json.dumps({"app": "audiobookshelf", "serverVersion": "9.9.9", "isInit": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    servers = []

    def start(name: str):
        key, crt = _self_signed(tmp_path, name)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        # Die Zertifikatsprüfung legt nach dem Handshake ohne Anfrage auf – gewollt, nicht protokollieren
        srv.handle_error = lambda *a: None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"https://127.0.0.1:{srv.server_address[1]}"

    yield start
    for s in servers:
        s.shutdown()


def test_self_signed_certificate_pinning(tls_server):
    url = tls_server("a")
    info = abs_api.probe_certificate(url)
    assert info is not None and not info.trusted and info.error and info.pem.startswith("-----BEGIN CERTIFICATE")
    with pytest.raises(UntrustedCertificate) as e:
        abs_api.verify_setting(url)
    assert e.value.info.sha256 == info.sha256
    with AbsClient.connect(url, pinned_sha256=info.sha256) as c:  # bestätigt → verbindet
        assert c.status()["serverVersion"] == "9.9.9"
    url_b = tls_server("b")  # anderes Zertifikat, gleiche Bestätigung → abgelehnt
    with pytest.raises(CertificateChanged) as e:
        AbsClient.connect(url_b, pinned_sha256=info.sha256)
    assert "geändert" in str(e.value) and e.value.expected == info.sha256
    assert abs_api.probe_certificate("http://127.0.0.1:1") is None  # http: kein Zertifikat


def test_trusted_context_uses_certifi():
    """Regression: ohne certifi galt jedes gültige Zertifikat als „nicht anerkannt“ (python.org-Python)."""
    assert abs_api.trusted_context().cert_store_stats()["x509_ca"] > 100


def test_unreachable_server():
    with pytest.raises(AbsError, match="nicht erreichbar"):
        abs_api.probe_certificate("https://127.0.0.1:9", timeout=2)


# -- Einstellungen ------------------------------------------------------------------

def test_abs_settings_roundtrip_and_key_in_ini(tmp_path: Path):
    from tv2m4b.config import save_settings, set_abs_key

    s = Settings(base=tmp_path)
    s.abs_url, s.abs_use_keyring, s.abs_library_id, s.abs_cert_sha256 = "https://abs.x", False, "lib9", "AB:CD"
    assert set_abs_key(s, "KEY") == "ini" and get_abs_key(s) == "KEY"
    save_settings(s)
    t = load_settings(tmp_path)
    assert (t.abs_url, t.abs_library_id, t.abs_cert_sha256, get_abs_key(t)) == ("https://abs.x", "lib9", "AB:CD", "KEY")
    set_abs_key(t, "")
    assert get_abs_key(t) == ""


# -- Reiter ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait(qapp, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_abs_tab_full_setup(qapp, fake, tmp_path, monkeypatch):
    from tv2m4b.gui import abs_tab
    from tv2m4b.gui.abs_tab import AbsTab

    s = Settings(base=tmp_path)
    s.ensure_dirs()
    s.abs_use_keyring = False
    (s.archive_path / "a.m4b").write_bytes(b"x")
    warnings = []
    monkeypatch.setattr(abs_tab.QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warnings.append(a[2]) or QMessageBox.StandardButton.Yes))
    tab = AbsTab(s)
    saved = []
    tab.settings_saved.connect(saved.append)
    assert "nicht angemeldet" in tab.login_label.text() and not tab.logout_btn.isEnabled()
    # http → rotes Band und Rückfrage
    tab.url.setText("abs.test")
    assert not tab.http_band.isVisibleTo(tab)
    tab.url.setText(URL)
    assert tab.http_band.isVisibleTo(tab)
    tab.check_connection()
    assert any("NICHT verschlüsselt" in w for w in warnings)
    assert _wait(qapp, lambda: "2.37.2" in tab.server_label.text())
    assert tab.settings.abs_url == URL and "unverschlüsselt" in tab.cert_label.text()

    # Anmelden über den Dialog (Passwort wird nirgends gespeichert)
    class FakeLogin:
        def __init__(self, *a, **k):
            from PySide6.QtWidgets import QLineEdit

            self.user, self.password = QLineEdit("ich"), QLineEdit("geheim")

        def exec(self):
            return True

    monkeypatch.setattr(abs_tab, "LoginDialog", FakeLogin)
    tab.keyring.setChecked(False)
    tab.login()
    assert _wait(qapp, lambda: tab.logged_in() and tab.library.count() > 1)
    assert tab.settings.abs_user == "ich" and tab.settings.abs_api_key_id == "k1"
    ini = s.ini_path.read_text()
    assert "geheim" not in ini and "KEY-k1" in ini  # Schlüssel (ohne Schlüsselbund) in der INI, nie das Passwort
    assert "angemeldet als <b>ich</b>" in tab.login_label.text()
    # nur Hörbuch-Bibliotheken, Empfehlung für eine eigene
    items = [tab.library.itemText(i) for i in range(tab.library.count())]
    assert items[0] == "– bitte wählen –" and any("Einzelne" in t for t in items) and not any("Podcasts" in t for t in items)
    assert "eigene Bibliothek" in tab.library_info.text()
    # vorhandene Bibliothek wählen
    tab.library.setCurrentIndex(tab.library.findData("lib1"))
    tab._library_chosen(tab.library.currentIndex())
    assert (tab.settings.abs_library_id, tab.settings.abs_folder_id, tab.settings.abs_folder_path) == ("lib1", "fo1",
                                                                                                        "/hoer")

    # eigene Bibliothek anlegen (Dialog nachgestellt)
    class FakeCreate:
        def __init__(self, list_dirs, libraries, parent=None, create=None):
            assert list_dirs("/data") == (["/data/medien"], True)
            with pytest.raises(AbsError, match="Invalid folder directory"):
                create("tv2m4b", "/tv2m4b")  # oberste Ebene: Server darf dort nicht schreiben
            self.created = create("tv2m4b", "/data/tv2m4b")

        def exec(self):
            return True

    monkeypatch.setattr(abs_tab, "CreateLibraryDialog", FakeCreate)
    tab.create_library()
    assert _wait(qapp, lambda: tab.settings.abs_library_name == "tv2m4b")
    assert tab.settings.abs_folder_path == "/data/tv2m4b" and "eigene Bibliothek" not in tab.library_info.text()
    assert load_settings(tmp_path).abs_library_name == "tv2m4b" and saved

    # Freigabe-Haken im Reiter
    from PySide6.QtCore import Qt

    from tv2m4b.release_state import ReleaseStore

    tab.table.item(0, abs_tab.C_RELEASE).setCheckState(Qt.CheckState.Checked)
    assert ReleaseStore(s.archive_path).released("abs") == {"a.m4b"}
    assert "1 von 1" in tab.summary.text()

    # Abmelden löscht den Schlüssel auf dem Server
    monkeypatch.setattr(abs_tab.QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    tab.logout()
    assert _wait(qapp, lambda: not tab.logged_in())
    assert fake.keys == {} and "KEY-k1" not in s.ini_path.read_text() and tab.settings.abs_library_id == "lib3"


def test_create_library_dialog_stays_open_on_server_error(qapp, monkeypatch):
    from tv2m4b.gui import abs_tab
    from tv2m4b.gui.abs_tab import CreateLibraryDialog

    shown = []
    monkeypatch.setattr(abs_tab.QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a[2])))

    calls = []

    def create(name, path):
        calls.append(path)
        if path == "/tv2m4b":
            raise AbsError('Bibliothek anlegen: HTTP 400 – Invalid request. Invalid folder directory "/tv2m4b"')
        return "BIB", []

    dlg = CreateLibraryDialog(lambda p: ({"": ["/data"], "/data": []}[p], True), [], create=create)
    dlg.show()
    assert _wait(qapp, lambda: dlg.dirs.count() == 1)
    dlg.accept()  # „/tv2m4b“ → Fehler: Dialog bleibt offen, kurzer Hinweis + ausführliche Erklärung
    assert _wait(qapp, lambda: "nicht anlegen" in dlg.conflict.text())
    assert dlg.isVisible() and dlg.created is None and dlg.ok.isEnabled() and dlg.ok.text() == "Bibliothek anlegen"
    assert shown and "schreiben" in shown[0] and "Meldung des Servers" in shown[0] and "/tv2m4b" in shown[0]
    dlg.open_dir("/data")
    assert _wait(qapp, lambda: dlg.current == "/data")
    assert dlg.conflict.text() == ""  # neuer Ordner gewählt → alte Meldung weg
    dlg.accept()
    assert _wait(qapp, lambda: dlg.created == ("BIB", []))
    assert calls == ["/tv2m4b", "/data/tv2m4b"] and not dlg.isVisible()


def test_form_fields_use_full_width_on_mac(qapp, tmp_path):
    """Regression (macOS-Stil): Ergebnistexte bekamen nur eine Zeile Höhe und waren abgeschnitten."""
    from PySide6.QtWidgets import QFormLayout

    from tv2m4b.gui.abs_tab import AbsTab, two_lines

    s = Settings(base=tmp_path)
    s.abs_use_keyring = False
    tab = AbsTab(s)
    forms = tab.findChildren(QFormLayout)
    assert forms and all(f.fieldGrowthPolicy() == QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow for f in forms)
    tab.resize(820, 700)
    tab.show()
    from tv2m4b.gui.widgets import set_info

    set_info(tab.cert_label, "nicht anerkannt, von dir bestätigt – SHA-256:\n" + two_lines("AB:" * 31 + "CD"))
    qapp.processEvents()
    lbl = tab.cert_label
    assert not lbl.wordWrap() and lbl.width() > 400
    assert lbl.height() >= 3 * lbl.fontMetrics().lineSpacing()  # alle drei Zeilen sichtbar
    assert "SHA-256" in lbl.toolTip()
    assert "\n" in two_lines("AB:" * 31 + "CD") and two_lines("AB:CD") == "AB:CD"
    tab.close()


def test_create_library_dialog_navigation_and_conflicts(qapp):
    from tv2m4b.gui.abs_tab import CreateLibraryDialog

    dirs = {"": ["/data", "/hoer"], "/data": ["/data/medien"], "/hoer": ["/hoer/x"], "/data/medien": []}
    libs = [Library("1", "Einzelne", "book", [Folder("f", "/hoer")])]
    dlg = CreateLibraryDialog(lambda p: (dirs[p], True), libs)
    assert _wait(qapp, lambda: dlg.dirs.count() == 2)
    assert [dlg.dirs.item(i).text() for i in range(2)] == ["data", "hoer"] and not dlg.up_btn.isEnabled()
    assert dlg.folder_path() == "/tv2m4b" and dlg.ok.isEnabled()
    dlg.open_dir("/hoer")  # innerhalb einer vorhandenen Bibliothek → gesperrt
    assert _wait(qapp, lambda: dlg.current == "/hoer")
    assert dlg.folder_path() == "/hoer/tv2m4b" and not dlg.ok.isEnabled() and "Einzelne" in dlg.conflict.text()
    dlg.go_up()
    assert _wait(qapp, lambda: dlg.current == "")
    dlg.open_dir("/data/medien")
    assert _wait(qapp, lambda: dlg.current == "/data/medien")
    dlg.subdir.setText("")
    assert dlg.folder_path() == "/data/medien" and dlg.ok.isEnabled() and dlg.conflict.text() == ""
    dlg.name.setText("  ")
    assert not dlg.ok.isEnabled()
