"""Upload-Benutzer und Upload-Adresse (seit 0.2.17): Rechte, Schlüssel je Rechner, Weg am Cloudflare vorbei.

Nachgebauter ABS-Server mit Benutzern und API-Schlüsseln (Verhalten wie im Quellcode v2.37.2):
``POST /api/users`` legt ohne ``isActive: true`` *inaktive* Benutzer an; ``PATCH`` ersetzt
``librariesAccessible`` komplett; Admins dürfen Schlüssel für andere Benutzer anlegen.
"""

import json
import os
import time
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tv2m4b import abs_api, abs_sync  # noqa: E402
from tv2m4b.abs_api import AbsClient, AbsError  # noqa: E402
from tv2m4b.config import Settings, get_abs_upload_key, set_abs_key  # noqa: E402

MAIN, DIRECT = "https://abs.test", "http://192.168.1.10:13378"


class FakeServer:
    def __init__(self, cloudflare: bool = True):
        self.cloudflare = cloudflare
        self.users = {"u0": {"id": "u0", "username": "admin", "type": "root", "isActive": True,
                             "permissions": {"upload": True}, "librariesAccessible": []}}
        self.keys = {"k0": {"id": "k0", "name": "tv2m4b (A)", "userId": "u0", "key": "ADMIN"}}
        self.direct_up = True  # Upload-Adresse erreichbar?
        self.uploads: list[tuple[str, str, int]] = []  # (Adresse, Benutzer, Größe)
        self.n = 0

    def user_of(self, req):
        k = req.headers.get("authorization", "").removeprefix("Bearer ")
        kid = next((i for i, v in self.keys.items() if v["key"] == k), None)
        return self.users.get(self.keys[kid]["userId"]) if kid else None

    def handler(self, req: httpx.Request) -> httpx.Response:
        host = f"{req.url.scheme}://{req.url.host}" + (f":{req.url.port}" if req.url.port else "")
        if host == DIRECT and not self.direct_up:
            raise httpx.ConnectError("nicht erreichbar")
        path, method = req.url.path, req.method
        headers = {"server": "cloudflare", "cf-ray": "x"} if self.cloudflare and host == MAIN else {}
        if path == "/status":
            return httpx.Response(200, json={"app": "audiobookshelf", "serverVersion": "2.37.2"}, headers=headers)
        me = self.user_of(req)
        if me is None or not me["isActive"]:
            return httpx.Response(401)
        admin = me["type"] in ("admin", "root")
        body = json.loads(req.content) if req.content and method in ("POST", "PATCH") and \
            req.headers.get("content-type", "").startswith("application/json") else {}
        if path == "/api/users" and method == "GET" and admin:
            return httpx.Response(200, json={"users": list(self.users.values())})
        if path == "/api/users" and method == "POST" and admin:
            self.n += 1
            uid = f"u{self.n}"
            perms = {"download": True, "update": False, "delete": False, "upload": False,
                     "accessAllLibraries": True, **body.get("permissions", {})}
            self.users[uid] = {"id": uid, "username": body["username"], "type": body["type"], "pw": body["password"],
                               "isActive": bool(body.get("isActive")), "permissions": perms,
                               "librariesAccessible": body.get("librariesAccessible", [])}
            return httpx.Response(200, json={"user": self.users[uid]})
        if path.startswith("/api/users/") and admin:
            uid = path.rsplit("/", 1)[1]
            if method == "DELETE":
                self.users.pop(uid)
                self.keys = {k: v for k, v in self.keys.items() if v["userId"] != uid}
                return httpx.Response(200)
            u = self.users[uid]
            if "password" in body:
                u["pw"] = body["password"]
            if "isActive" in body:
                u["isActive"] = body["isActive"]
            u["permissions"].update(body.get("permissions", {}))
            if "librariesAccessible" in body:
                u["librariesAccessible"] = body["librariesAccessible"]  # ersetzt komplett (wie ABS)
            return httpx.Response(200, json={"user": u})
        if path == "/api/api-keys" and method == "GET" and admin:
            return httpx.Response(200, json={"apiKeys": [{k: v for k, v in x.items() if k != "key"}
                                                         for x in self.keys.values()]})
        if path == "/api/api-keys" and method == "POST" and admin:
            self.n += 1
            kid = f"k{self.n}"
            self.keys[kid] = {"id": kid, "name": body["name"], "userId": body["userId"], "key": f"KEY-{kid}"}
            return httpx.Response(200, json={"apiKey": {"id": kid, "name": body["name"], "apiKey": f"KEY-{kid}"}})
        if path.startswith("/api/api-keys/") and method == "DELETE" and admin:
            self.keys.pop(path.rsplit("/", 1)[1], None)
            return httpx.Response(200)
        if path == "/api/libraries":
            libs = [{"id": "lib", "name": "tv2m4b", "mediaType": "book", "folders": [{"id": "fo", "fullPath": "/x"}]},
                    {"id": "lib2", "name": "andere", "mediaType": "book", "folders": [{"id": "f2", "fullPath": "/y"}]}]
            if not admin and not me["permissions"].get("accessAllLibraries"):
                libs = [x for x in libs if x["id"] in me["librariesAccessible"]]
            return httpx.Response(200, json={"libraries": libs})
        if path == "/api/upload":
            size = len(req.read())
            if self.cloudflare and host == MAIN and size > 1_000:  # Grenze im Test: 1000 Bytes
                return httpx.Response(413, text="Payload Too Large")
            if not me["permissions"].get("upload"):
                return httpx.Response(403)
            if b'name="overwrite"' in req.content and not (me["permissions"].get("update") and
                                                           me["permissions"].get("delete")):
                return httpx.Response(403)  # seit ABS v2.39
            self.uploads.append((host, me["username"], size))
            return httpx.Response(200)
        return httpx.Response(404 if admin else 403)


@pytest.fixture
def server(monkeypatch):
    srv = FakeServer()
    monkeypatch.setattr(AbsClient, "transport", httpx.MockTransport(srv.handler))
    monkeypatch.setattr(abs_api, "probe_certificate", lambda url, timeout=10: None)  # kein echtes TLS im Test
    return srv


def settings_for(tmp_path: Path, name: str) -> Settings:
    s = Settings(base=tmp_path / name)
    s.ensure_dirs()
    s.abs_use_keyring = False
    s.abs_url, s.abs_user, s.abs_library_id, s.abs_folder_id = MAIN, "admin", "lib", "fo"
    set_abs_key(s, "ADMIN")
    return s


def test_api_upload_user_rights_keys_and_cloudflare(server: FakeServer):
    with AbsClient.connect(MAIN, "ADMIN") as c:
        assert c.status()["behindCloudflare"] is True
        assert c.find_user("TV2M4B-upload") is None
        u = c.create_upload_user("tv2m4b-upload", ["lib"])
        assert u["isActive"] and u["type"] == "user" and u["librariesAccessible"] == ["lib"]
        p = u["permissions"]
        assert p["upload"] and p["update"] and p["delete"] and not p["download"] and not p["accessAllLibraries"]
        assert len(server.users[u["id"]]["pw"]) >= 32  # Zufallskennwort, nirgends gespeichert
        assert c.find_user("TV2M4B-upload")["id"] == u["id"]  # Groß/Klein egal
        u = c.grant_upload(c.find_user("tv2m4b-upload"), ["lib2"])
        assert server.users[u["id"]]["librariesAccessible"] == ["lib", "lib2"]  # ergänzt, nicht ersetzt
        key, kid = c.create_key_for(u["id"], "tv2m4b-upload (A)")
        assert [k["id"] for k in c.api_keys(u["id"])] == [kid]
    with AbsClient.connect(DIRECT, key) as up:  # Upload-Benutzer: sieht nur seine Bibliotheken, darf sonst nichts
        assert {lib.id for lib in up.libraries()} == {"lib", "lib2"}
        with pytest.raises(AbsError):
            up.find_user("admin")


def test_413_message_explains_cloudflare(server: FakeServer, tmp_path: Path):
    f = tmp_path / "gross.m4b"
    f.write_bytes(b"x" * 5000)
    with AbsClient.connect(MAIN, "ADMIN") as c, pytest.raises(AbsError, match="Cloudflare.*Upload-User"):
        c.upload("lib", "fo", f, "A", None, "gross")


def test_route_and_plan_limit(server: FakeServer, tmp_path: Path):
    from tv2m4b.gui.abs_tab import UploadRoute

    s = settings_for(tmp_path, "A")
    assert UploadRoute(s, True, False).limit_mb == 100 and UploadRoute(s, False, False).limit_mb is None
    assert UploadRoute(s, True, True).limit_mb is None  # Upload-Adresse erreichbar → keine Grenze
    assert UploadRoute(s, True, False).upload_client(s) is None  # ohne Upload-Benutzer: Admin-Client
    big, small = tmp_path / "gross.m4b", tmp_path / "klein.m4b"
    big.write_bytes(b"x" * 3_000_000)
    small.write_bytes(b"x" * 1000)
    plan = abs_sync.build_plan([big, small], {big.name, small.name}, {}, [], {}, limit_mb=2)
    by = {p.name: p for p in plan}
    assert by[big.name].action == "too_big" and "Grenze 2 MB" in by[big.name].reason
    assert by[small.name].action == "new" and by[big.name].text.startswith("⏸ zu groß")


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


def test_dialog_two_machines_renew_logout_delete(qapp, server: FakeServer, tmp_path: Path, monkeypatch):
    from tv2m4b.gui import abs_tab
    from tv2m4b.gui import theme
    from tv2m4b.gui.abs_tab import AbsTab, UploadUserDialog, check_upload_address

    answers = []
    monkeypatch.setattr(abs_tab.QMessageBox, "warning", staticmethod(
        lambda *a, **k: answers.append(a[2]) or QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(abs_tab.QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(abs_tab.QMessageBox, "information", staticmethod(lambda *a, **k: answers.append(a[2])))
    monkeypatch.setattr(abs_api, "host_label", lambda: "A")

    # --- Rechner A: Benutzer anlegen, Upload-Adresse (http) prüfen ---
    tab_a = AbsTab(settings_for(tmp_path, "A"))
    assert tab_a.upload_btn.text() == "Upload-User erzeugen …" and not tab_a.upload_dot.isVisibleTo(tab_a)
    dlg = UploadUserDialog(tab_a)
    assert _wait(qapp, lambda: "noch nicht" in dlg.user_label.text())
    assert dlg.create_btn.isEnabled() and not dlg.renew_btn.isEnabled()
    dlg.setup()
    assert _wait(qapp, lambda: tab_a.upload_user_ready())
    up_user = next(u for u in server.users.values() if u["username"] == "tv2m4b-upload")
    key_a = tab_a.settings.abs_upload_key_id
    assert server.keys[key_a]["name"] == "tv2m4b-upload (A)" and server.keys[key_a]["userId"] == up_user["id"]
    assert "KEY-" in (tmp_path / "A" / "tv2m4b.ini").read_text() and "pw" not in tab_a.settings.abs_upload_key_ini
    dlg.addr.setText(DIRECT)
    assert dlg.http_band.isVisibleTo(dlg)
    dlg.check_address()
    assert any("NICHT verschlüsselt" in a for a in answers)  # http: Warnung, aber erlaubt
    assert _wait(qapp, lambda: "derselbe Server" in dlg.addr_label.text())
    assert tab_a.settings.abs_upload_url == DIRECT and tab_a._direct_ok is True
    tab_a._show_upload_state()
    assert tab_a.upload_dot.isVisibleTo(tab_a) and theme.tokens().success in tab_a.upload_dot.styleSheet()  # grün
    assert "aktiv" in tab_a.upload_state.text()

    # --- Rechner B: vorhandenen Benutzer finden, eigenen Schlüssel ohne Kennwort ---
    monkeypatch.setattr(abs_api, "host_label", lambda: "B")
    tab_b = AbsTab(settings_for(tmp_path, "B"))
    dlg_b = UploadUserDialog(tab_b)
    assert _wait(qapp, lambda: "vorhanden" in dlg_b.user_label.text())
    assert not dlg_b.create_btn.isEnabled() and dlg_b.renew_btn.isEnabled()
    assert dlg_b.key_list.count() == 1 and "(A)" in dlg_b.key_list.item(0).text()
    dlg_b.setup()
    assert _wait(qapp, lambda: tab_b.upload_user_ready())
    key_b = tab_b.settings.abs_upload_key_id
    assert key_b != key_a and key_a in server.keys and server.keys[key_b]["name"] == "tv2m4b-upload (B)"
    assert len([u for u in server.users.values() if u["username"] == "tv2m4b-upload"]) == 1
    # B erneuert: nur B's Schlüssel wird ersetzt
    dlg_b.setup()
    assert _wait(qapp, lambda: tab_b.settings.abs_upload_key_id not in (key_b, ""))
    assert key_b not in server.keys and key_a in server.keys
    # Upload-Adresse nicht erreichbar → grau, Prüfung sagt warum
    server.direct_up = False
    ok, detail = check_upload_address(tab_a.settings)
    assert not ok and "nicht erreichbar" in detail
    tab_a.set_route(False)
    assert theme.tokens().text_secondary in tab_a.upload_dot.styleSheet() and "nicht erreichbar" in tab_a.upload_state.text()
    server.direct_up = True
    # Kennwort ändern (als Admin, wird nicht gespeichert)

    class PW:
        def __init__(self, *a, **k):
            from PySide6.QtWidgets import QLineEdit

            self.pw1, self.pw2 = QLineEdit("neu-geheim-123"), QLineEdit("neu-geheim-123")

        def exec(self):
            return True

    monkeypatch.setattr(abs_tab, "PasswordDialog", PW)
    dlg_b.change_password()
    assert _wait(qapp, lambda: server.users[up_user["id"]]["pw"] == "neu-geheim-123")
    assert "neu-geheim" not in (tmp_path / "B" / "tv2m4b.ini").read_text()
    # A meldet sich ab: nur A's Schlüssel weg
    dlg.logout_machine()
    assert _wait(qapp, lambda: not tab_a.upload_user_ready())
    assert key_a not in server.keys and get_abs_upload_key(tab_a.settings) == ""
    # B löscht den Benutzer (alle Rechner betroffen)
    dlg_b.delete_user()
    assert _wait(qapp, lambda: not tab_b.upload_user_ready())
    assert not any(u["username"] == "tv2m4b-upload" for u in server.users.values())
    assert any("ALLE Rechner" in a for a in answers)


def test_transfer_routes_big_files_over_direct_address(qapp, server: FakeServer, tmp_path: Path, monkeypatch):
    """Groß über die Upload-Adresse; ist sie weg: klein über Cloudflare (Upload-Benutzer), groß wartet."""
    from tv2m4b.gui.abs_tab import UploadRoute

    with AbsClient.connect(MAIN, "ADMIN") as c:
        u = c.create_upload_user("tv2m4b-upload", ["lib"])
        key, _ = c.create_key_for(u["id"], "x")
    s = settings_for(tmp_path, "A")
    from tv2m4b.config import set_abs_upload_key

    set_abs_upload_key(s, key)
    s.abs_upload_key_id, s.abs_upload_url = "x", DIRECT
    big = tmp_path / "gross.m4b"
    big.write_bytes(b"x" * 5000)
    route = UploadRoute(s, True, True)
    with route.upload_client(s) as up:
        up.upload("lib", "fo", big, "A", None, "gross")
    assert server.uploads[-1] == (DIRECT, "tv2m4b-upload", server.uploads[-1][2])
    route = UploadRoute(s, True, False)  # Upload-Adresse nicht erreichbar
    small = tmp_path / "klein.m4b"
    small.write_bytes(b"x" * 100)
    with route.upload_client(s) as up:
        up.upload("lib", "fo", small, "A", None, "klein")
        with pytest.raises(AbsError, match="413"):
            up.upload("lib", "fo", big, "A", None, "gross")
    assert server.uploads[-1][:2] == (MAIN, "tv2m4b-upload")  # klein: über Cloudflare, mit Upload-Benutzer


def test_old_upload_user_gets_replace_rights(qapp, server: FakeServer, tmp_path: Path):
    """Upload-Benutzer von vor 0.4.0 (nur hochladen): Ersetzen scheitert mit Erklärung, tv2m4b ergänzt die Rechte."""
    from tv2m4b.gui.abs_tab import AbsTab

    s = settings_for(tmp_path, "A")
    f = tmp_path / "buch.m4b"
    f.write_bytes(b"x" * 100)
    with AbsClient.connect(MAIN, "ADMIN") as c:
        u = c.create_upload_user("tv2m4b-upload", ["lib"])
        server.users[u["id"]]["permissions"].update(update=False, delete=False)
        key, _ = c.create_key_for(u["id"], "x")
        s.abs_upload_user = "tv2m4b-upload"
        with AbsClient.connect(DIRECT, key) as up:
            up.upload("lib", "fo", f, "A", None, "buch")  # neu: geht auch ohne die Rechte
            with pytest.raises(AbsError, match="Ändern.*Löschen"):
                up.upload("lib", "fo", f, "A", None, "buch", overwrite=True)
            AbsTab._ensure_replace_rights(c, s)
            up.upload("lib", "fo", f, "A", None, "buch", overwrite=True)
        perms = server.users[u["id"]]["permissions"]
        assert perms["update"] and perms["delete"] and not perms["download"] and not perms["accessAllLibraries"]
        # Ein Admin-Konto wird nie umgestellt
        s.abs_upload_user = "admin"
        AbsTab._ensure_replace_rights(c, s)
        assert server.users["u0"]["permissions"] == {"upload": True}
