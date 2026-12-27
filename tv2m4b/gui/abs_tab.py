"""Reiter „Audiobookshelf“: Server, Anmeldung, Bibliothek und Freigaben (seit 0.2.13).

Aufbau wie der Reiter „WebDAV“: oben die Verbindung, darunter Freigaben und Abgleich
(seit 0.2.15, Logik in ``abs_sync``):

* **Server**: Adresse, „Verbindung prüfen“ (Erreichbarkeit, Version, Zertifikat). Bei
  einem nicht anerkannten Zertifikat (z. B. selbstsigniert) wird der Fingerabdruck zur
  Bestätigung gezeigt und danach nur noch genau dieses Zertifikat akzeptiert. ``http``
  geht, aber mit deutlicher Warnung (rotes Band, Rückfrage).
* **Anmeldung**: Benutzername/Passwort einmalig → tv2m4b legt einen API-Schlüssel an und
  speichert nur diesen (Schlüsselbund). „Abmelden“ löscht ihn auf dem Server.
* **Bibliothek**: Auswahl einer vorhandenen Hörbuch-Bibliothek oder „Bibliothek anlegen …“
  mit Ordnerwahl über den Dateibrowser des Servers. Überschneidungen mit anderen
  Bibliotheken werden verhindert (Hörbücher erschienen sonst doppelt).

* **Abgleich**: *Abgleichen* zeigt je Hörbuch, was zu tun ist; *Freigegebene übertragen*
  lädt neue hoch und ersetzt geänderte an Ort und Stelle (Hörfortschritt bleibt). Fälle,
  die nur durch Löschen und neu Anlegen gehen, werden gesammelt und einzeln zur Freigabe
  vorgelegt – mit Warnung, dass Hörfortschritt und Lesezeichen verloren gehen.

Alle Serverzugriffe laufen im Hintergrund (``run_in_background``).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import abs_api, abs_sync
from ..abs_api import AbsClient, AbsError, CertificateChanged, Library, UntrustedCertificate
from ..config import Settings, get_abs_key, get_abs_upload_key, save_settings, set_abs_key, set_abs_upload_key
from ..release_state import ReleaseStore
from . import theme
from .widgets import CheckBoxDelegate, form_layout, format_size, info_label, run_in_background, set_info

log = logging.getLogger(__name__)

TARGET = "abs"
C_NAME, C_RELEASE, C_STATE, C_SIZE = range(4)
def two_lines(sha256: str) -> str:
    """Fingerabdruck „AB:CD:…“ (95 Zeichen ohne Leerzeichen, nicht umbrechbar) in zwei Zeilen."""
    half = len(sha256) // 2 // 3 * 3  # an einem Doppelpunkt teilen
    return f"{sha256[:half]}\n{sha256[half:]}" if len(sha256) > 50 else sha256


HTTP_WARNING = ("<b>Unverschlüsselte Verbindung (http)</b>: API-Schlüssel und Hörbücher gehen im Klartext über "
                "das Netz und können mitgelesen werden. Wenn möglich <b>https://</b> verwenden.")


def confirm_certificate(parent, err) -> bool:
    """Nicht anerkanntes oder geändertes Zertifikat zur Bestätigung zeigen. ``True`` = vertrauen."""
    info = err.info
    if isinstance(err, CertificateChanged):
        text = str(err) + "\n\nNeues Zertifikat jetzt bestätigen?"
        title = "Zertifikat geändert"
    else:
        text = ("Das Zertifikat des Servers ist nicht von einer anerkannten Stelle bestätigt (z. B. "
                f"selbstsigniert).\nGrund: {info.error}\n\nFingerabdruck (SHA-256):\n{two_lines(info.sha256)}\n\n"
                "Vergleiche ihn mit dem Fingerabdruck auf dem Server. Wenn du ihm vertraust, akzeptiert "
                "tv2m4b künftig genau dieses Zertifikat – und meldet sich, falls es sich ändert.\n\n"
                "Zertifikat vertrauen?")
        title = "Zertifikat bestätigen"
    box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    ok = box.exec() == QMessageBox.StandardButton.Yes
    if ok:
        log.info("ABS: Zertifikat %s bestätigt", info.sha256)
    return ok


def check_upload_address(s: Settings, timeout: float = 5.0) -> tuple[bool, str]:
    """Ist die Upload-Adresse erreichbar und ist es **derselbe** Server? (im Hintergrund aufrufen)

    Geprüft mit dem Schlüssel des Upload-Benutzers: Sieht er die Zielbibliothek, antwortet unter
    der Adresse der richtige Server, und der Upload-Benutzer darf dorthin hochladen.
    """
    key = get_abs_upload_key(s)
    if not (s.abs_upload_url and key):
        return False, "nicht eingerichtet"
    try:
        with AbsClient.connect(s.abs_upload_url, key, s.abs_upload_cert_sha256, timeout=timeout) as c:
            c.status()
            libs = {lib.id for lib in c.libraries()}
    except (UntrustedCertificate, CertificateChanged) as e:
        return False, f"Zertifikat: {e}"
    except AbsError as e:
        return False, str(e)
    if s.abs_library_id not in libs:
        return False, ("Unter der Upload-Adresse ist die Zielbibliothek nicht sichtbar – anderer Server, oder der "
                       "Upload-Benutzer hat keine Rechte für diese Bibliothek.")
    return True, "erreichbar, derselbe Server"


class UploadRoute:
    """Ergebnis der Prüfung vor dem Abgleich: Wie wird hochgeladen, gilt eine Grenze?"""

    def __init__(self, s: Settings, behind_cloudflare: bool, direct_ok: bool, detail: str = ""):
        self.direct_ok, self.detail = direct_ok, detail
        self.has_upload_user = bool(get_abs_upload_key(s))
        # Grenze nur, wenn Cloudflare davor ist und die Upload-Adresse nicht genutzt werden kann
        self.limit_mb = None if direct_ok or not behind_cloudflare else max(1, s.abs_upload_limit_mb)

    def upload_client(self, s: Settings) -> AbsClient | None:
        """Client für die Uploads (``None`` = mit dem Admin-Client hochladen). Im Hintergrund aufrufen."""
        key = get_abs_upload_key(s)
        if self.direct_ok:
            return AbsClient.connect(s.abs_upload_url, key, s.abs_upload_cert_sha256)
        if key:  # kleine Hörbücher über die Hauptadresse – ebenfalls mit dem Upload-Benutzer
            return AbsClient.connect(s.abs_url, key, s.abs_cert_sha256)
        return None


class PasswordDialog(QDialog):
    def __init__(self, username: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kennwort ändern")
        form = form_layout(self)
        info = QLabel(f"Neues Kennwort für <b>{username}</b>.<br>tv2m4b braucht es nicht (es lädt mit API-Schlüsseln "
                      "hoch) und speichert es nicht – nur nötig, wenn du dich selbst als dieser Benutzer anmelden "
                      "willst.")
        info.setWordWrap(True)
        info.setMinimumWidth(360)
        form.addRow(info)
        self.pw1, self.pw2 = QLineEdit(), QLineEdit()
        for w in (self.pw1, self.pw2):
            w.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Kennwort:", self.pw1)
        form.addRow("Wiederholen:", self.pw2)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._check)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _check(self):
        if len(self.pw1.text()) < 8 or self.pw1.text() != self.pw2.text():
            QMessageBox.information(self, "Kennwort", "Bitte zweimal dasselbe Kennwort mit mindestens 8 Zeichen eingeben.")
            return
        self.accept()


class UploadUserDialog(QDialog):
    """„Upload-User erzeugen“: eingeschränkter Upload-Benutzer, Schlüssel je Rechner, Upload-Adresse.

    * Der Benutzer liegt **auf dem Server** und wird von allen Rechnern geteilt. Jeder Rechner
      bekommt einen **eigenen** API-Schlüssel („tv2m4b-upload (Rechnername)“), den ein Admin
      anlegt – das Kennwort des Benutzers braucht dafür niemand (es ist zufällig und nirgends
      gespeichert; „Kennwort ändern“ nur für eine eigene Anmeldung als dieser Benutzer).
    * Rechte: hochladen und ersetzen (ändern/löschen, verlangt ABS seit v2.39), kein Herunterladen,
      nur die Zielbibliothek(en); Bibliotheken werden ergänzt, nie
      entfernt (andere Rechner nutzen vielleicht eine andere).
    * Upload-Adresse: z. B. die IP im Heimnetz, am Cloudflare-Tunnel vorbei (Cloudflare lässt nur
      100 MB je Upload durch). http ist möglich, mit Warnung; geprüft wird, ob dort derselbe Server
      antwortet.
    """

    def __init__(self, tab: "AbsTab"):
        super().__init__(tab)
        self.tab = tab
        self.user: dict | None = None
        self.keys: list[dict] = []
        self.setWindowTitle("Upload-Benutzer und Upload-Adresse")
        lay = QVBoxLayout(self)
        # Zeilen selbst umbrechen: Mit automatischem Umbruch unterschätzt Qt die Mindesthöhe des Dialogs,
        # und die unteren Bereiche wurden gestaucht (Bildschirmfoto-Prüfung im macOS-Stil)
        hint = QLabel("Läuft der Server hinter <b>Cloudflare</b>, lässt Cloudflare höchstens <b>100 MB</b> je Upload "
                      "durch –<br>längere Hörbücher (ab etwa 4 Stunden) kämen nicht an. Abhilfe: Uploads über eine<br>"
                      "<b>Upload-Adresse am Cloudflare vorbei</b> (z. B. die IP des Servers im Heimnetz oder per VPN)<br>"
                      "mit einem eigenen Benutzer, der nur in der <b>tv2m4b-Bibliothek</b> hochladen<br>und "
                      "ersetzen darf. Alles andere läuft weiter über die Hauptadresse.")
        hint.setMinimumWidth(1)
        lay.addWidget(hint)

        g = QGroupBox("Upload-Benutzer auf dem Server")
        f = form_layout(g)
        self.name = QLineEdit(tab.settings.abs_upload_user or abs_api.UPLOAD_USER_DEFAULT)
        f.addRow("Benutzername:", self.name)
        self.user_label = info_label("–")
        f.addRow("Zustand:", self.user_label)
        row = QHBoxLayout()
        self.check_btn = QPushButton("Prüfen")
        self.check_btn.clicked.connect(self.check_user)
        self.create_btn = QPushButton("Anlegen")
        self.create_btn.setToolTip("Benutzer anlegen (hochladen und ersetzen, nur die Zielbibliothek) und Schlüssel für "
                                   "diesen Rechner erzeugen")
        self.create_btn.clicked.connect(self.setup)
        self.renew_btn = QPushButton("Schlüssel für diesen Rechner erneuern")
        self.renew_btn.setToolTip("Neuen API-Schlüssel für diesen Rechner anlegen (der bisherige dieses Rechners "
                                  "wird gelöscht; andere Rechner bleiben unberührt)")
        self.renew_btn.clicked.connect(self.setup)
        self.pw_btn = QPushButton("Kennwort ändern …")
        self.pw_btn.clicked.connect(self.change_password)
        for b in (self.check_btn, self.create_btn, self.renew_btn, self.pw_btn):
            row.addWidget(b)
        row.addStretch(1)
        f.addRow("", row)
        lay.addWidget(g)

        g = QGroupBox("Schlüssel der Rechner für diesen Benutzer")
        v = QVBoxLayout(g)
        self.key_list = QListWidget()
        self.key_list.setMaximumHeight(110)
        v.addWidget(self.key_list)
        row = QHBoxLayout()
        self.del_key_btn = QPushButton("Ausgewählten Schlüssel löschen")
        self.del_key_btn.clicked.connect(self.delete_selected_key)
        self.del_user_btn = QPushButton("Upload-Benutzer auf dem Server löschen …")
        self.del_user_btn.clicked.connect(self.delete_user)
        row.addWidget(self.del_key_btn)
        row.addStretch(1)
        row.addWidget(self.del_user_btn)
        v.addLayout(row)
        lay.addWidget(g)

        g = QGroupBox("Upload-Adresse (dieser Rechner)")
        f = form_layout(g)
        # Zeilen selbst umbrechen (umbrechende Texte bekommen im Formular sonst zu wenig Höhe, vgl. info_label)
        self.http_band = QLabel("<b>Unverschlüsselt (http)</b>: Der Schlüssel des Upload-Benutzers geht bei jedem "
                                "Upload<br>im Klartext mit – nur im Heimnetz oder per VPN verwenden. Wird er mitgelesen, "
                                "kann damit<br>„nur“ in die tv2m4b-Bibliothek hochgeladen werden.")
        theme.banner(self.http_band, "danger")
        self.http_band.setWordWrap(False)  # Zeilen sind selbst umbrochen (siehe oben)
        self.http_band.setMinimumWidth(1)
        f.addRow(self.http_band)
        row = QHBoxLayout()
        self.addr = QLineEdit(tab.settings.abs_upload_url)
        self.addr.setPlaceholderText("z. B. http://192.168.1.10:13378 – leer = über die Hauptadresse")
        self.addr.textChanged.connect(lambda t: self.http_band.setVisible(abs_api.is_plain_http(t)))
        self.addr_btn = QPushButton("Prüfen und speichern")
        self.addr_btn.clicked.connect(self.check_address)
        row.addWidget(self.addr, 1)
        row.addWidget(self.addr_btn)
        f.addRow("Adresse:", row)
        self.addr_label = info_label("–")
        f.addRow("Ergebnis:", self.addr_label)
        self.limit = QSpinBox()
        self.limit.setRange(1, 100_000)
        self.limit.setSuffix(" MB")
        self.limit.setValue(tab.settings.abs_upload_limit_mb)
        self.limit.setToolTip("Cloudflare Free/Pro: 100 MB, Business: 200 MB, Enterprise: 500 MB. Gilt nur, wenn "
                              "der Server hinter Cloudflare läuft (wird erkannt).")
        self.limit.valueChanged.connect(lambda v: self.tab._save(abs_upload_limit_mb=v))
        f.addRow("Upload-Grenze über Cloudflare:", self.limit)
        lay.addWidget(g)
        self.http_band.setVisible(abs_api.is_plain_http(self.addr.text()))

        row = QHBoxLayout()
        self.logout_btn = QPushButton("Diesen Rechner abmelden")
        self.logout_btn.setToolTip("Schlüssel dieses Rechners auf dem Server löschen und hier vergessen")
        self.logout_btn.clicked.connect(self.logout_machine)
        close = QPushButton("Schließen")
        close.clicked.connect(self.accept)
        row.addWidget(self.logout_btn)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self._update_buttons()
        self.resize(max(680, self.sizeHint().width()), self.sizeHint().height())
        self.check_user()

    # -- Hilfen ------------------------------------------------------------
    @property
    def s(self) -> Settings:
        return self.tab.settings

    def _bg(self, work, done, what: str) -> None:
        """Serverzugriff im Hintergrund, Knöpfe solange gesperrt."""
        self._busy(True)

        def ok(result):
            self._busy(False)
            done(result)

        def failed(msg):
            self._busy(False)
            QMessageBox.warning(self, what, msg)

        run_in_background(work, ok, failed)

    def _busy(self, on: bool) -> None:
        for b in (self.check_btn, self.create_btn, self.renew_btn, self.pw_btn, self.del_key_btn, self.del_user_btn,
                  self.addr_btn, self.logout_btn):
            b.setEnabled(not on)
        if not on:
            self._update_buttons()

    def own_key(self) -> bool:
        return bool(self.s.abs_upload_key_id and get_abs_upload_key(self.s))

    def _update_buttons(self) -> None:
        exists = self.user is not None
        self.create_btn.setEnabled(not exists)
        self.renew_btn.setEnabled(exists)
        self.pw_btn.setEnabled(exists)
        self.del_user_btn.setEnabled(exists)
        self.del_key_btn.setEnabled(bool(self.keys))
        self.logout_btn.setEnabled(self.own_key())

    def _forget_local(self, **extra) -> None:
        """Schlüssel dieses Rechners hier vergessen (auf dem Server ist er dann schon gelöscht)."""
        s2 = replace(self.s)
        set_abs_upload_key(s2, "")
        self.tab._save(abs_upload_key_ini=s2.abs_upload_key_ini, abs_upload_key_id="", **extra)

    # -- Benutzer ------------------------------------------------------------
    def check_user(self) -> None:
        name = self.name.text().strip()
        if not name:
            return

        def work(_r):
            with self.tab._client() as c:
                user = c.find_user(name)
                return user, (c.api_keys(user["id"]) if user else [])

        def done(result):
            self.user, self.keys = result
            self._show_user()

        self._bg(work, done, "Upload-Benutzer")

    def _show_user(self) -> None:
        u = self.user
        if u is None:
            set_info(self.user_label, f"„{self.name.text().strip()}“ gibt es auf dem Server noch nicht.")
        else:
            perms = u.get("permissions", {})
            libs = AbsClient.libraries_of(u)
            names = {lib.id: lib.name for lib in self.tab._libraries}
            lib_text = ", ".join(names.get(x, x) for x in libs) or "keine"
            ok_rights = all(perms.get(x) for x in ("upload", "update", "delete")) and not perms.get("accessAllLibraries")
            target = self.s.abs_library_id in libs or perms.get("accessAllLibraries")
            warn = "" if ok_rights and u.get("isActive") and target else \
                "<br>" + theme.status_html("warning", "Rechte/Bibliothek passen nicht – „Schlüssel für diesen "
                                           "Rechner erneuern“ korrigiert das.")
            set_info(self.user_label, theme.status_html("ok", "") + f"vorhanden ({u.get('type')}, {'aktiv' if u.get('isActive') else 'INAKTIV'}) · "
                                      f"Bibliotheken: {lib_text}{warn}")
        self.key_list.clear()
        own = self.s.abs_upload_key_id
        for k in self.keys:
            used = (k.get("lastUsedAt") or "")[:10] or "nie"
            text = f"{k.get('name')}  ·  zuletzt benutzt: {used}{'  ·  (dieser Rechner)' if k.get('id') == own else ''}"
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, k.get("id"))
            self.key_list.addItem(it)
        self._update_buttons()

    def setup(self) -> None:
        """Anlegen bzw. für diesen Rechner einrichten: Benutzer (falls nötig), Rechte, eigener Schlüssel."""
        name = self.name.text().strip()
        lib = self.s.abs_library_id
        if not name:
            return
        if not lib:
            QMessageBox.information(self, "Upload-Benutzer", "Bitte zuerst eine Bibliothek als Ziel wählen.")
            return
        old_key_id = self.s.abs_upload_key_id

        def work(_r):
            with self.tab._client() as c:
                user = c.find_user(name) or c.create_upload_user(name, [lib])
                if user.get("type") != "user":
                    raise AbsError(f"„{name}“ ist ein Konto vom Typ „{user.get('type')}“ – als Upload-Benutzer bitte "
                                   "einen eigenen Namen wählen (nur ein normaler Benutzer wird eingeschränkt).")
                user = c.grant_upload(user, [lib])
                if old_key_id:  # bisherigen Schlüssel *dieses* Rechners ersetzen
                    try:
                        c.delete_api_key(old_key_id)
                    except AbsError as e:
                        log.warning("Alter Upload-Schlüssel nicht gelöscht: %s", e)
                key, key_id = c.create_key_for(user["id"], abs_api.upload_key_name())
                return user, key, key_id, c.api_keys(user["id"])

        def done(result):
            user, key, key_id, keys = result
            s2 = replace(self.s)
            set_abs_upload_key(s2, key)
            self.tab._save(abs_upload_user=user["username"], abs_upload_user_id=user["id"], abs_upload_key_id=key_id,
                           abs_upload_key_ini=s2.abs_upload_key_ini)
            self.user, self.keys = user, keys
            self._show_user()
            self.tab.status.emit(f"Upload-Benutzer „{user['username']}“ für diesen Rechner eingerichtet")
            if self.addr.text().strip():
                self.check_address()

        self._bg(work, done, "Upload-Benutzer einrichten")

    def change_password(self) -> None:
        if self.user is None:
            return
        dlg = PasswordDialog(self.user["username"], self)
        if not dlg.exec():
            return
        pw, uid = dlg.pw1.text(), self.user["id"]
        dlg.pw1.clear()
        dlg.pw2.clear()

        def work(_r):
            with self.tab._client() as c:
                c.set_password(uid, pw)

        self._bg(work, lambda _r: QMessageBox.information(self, "Kennwort", "Kennwort geändert (nicht gespeichert)."),
                 "Kennwort ändern")

    def delete_selected_key(self) -> None:
        it = self.key_list.currentItem()
        if it is None:
            QMessageBox.information(self, "Schlüssel", "Bitte zuerst einen Schlüssel in der Liste auswählen.")
            return
        key_id = it.data(Qt.ItemDataRole.UserRole)
        own = key_id == self.s.abs_upload_key_id
        if QMessageBox.question(self, "Schlüssel löschen", f"Schlüssel „{it.text().split('  ·')[0]}“ auf dem Server "
                                "löschen?" + ("\n\nDas ist der Schlüssel dieses Rechners." if own else
                                             "\n\nDer betroffene Rechner kann danach nicht mehr hochladen, bis dort "
                                             "„Schlüssel für diesen Rechner erneuern“ gewählt wird.")) \
                != QMessageBox.StandardButton.Yes:
            return
        uid = self.user["id"] if self.user else None

        def work(_r):
            with self.tab._client() as c:
                c.delete_api_key(key_id)
                return c.api_keys(uid)

        def done(keys):
            self.keys = keys
            if own:
                self._forget_local()
            self._show_user()

        self._bg(work, done, "Schlüssel löschen")

    def delete_user(self) -> None:
        if self.user is None:
            return
        if QMessageBox.warning(
                self, "Upload-Benutzer löschen",
                f"Den Upload-Benutzer „{self.user['username']}“ auf dem Server löschen?\n\nDas betrifft ALLE Rechner: "
                "Keiner kann danach mehr über ihn hochladen (Uploads laufen dann wieder mit dem Admin-Schlüssel über "
                "die Hauptadresse). Hörbücher bleiben erhalten.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        uid = self.user["id"]

        def work(_r):
            with self.tab._client() as c:
                c.delete_user(uid)

        def done(_r):
            self.user, self.keys = None, []
            self._forget_local(abs_upload_user_id="")
            self._show_user()
            self.tab.status.emit("Upload-Benutzer gelöscht")

        self._bg(work, done, "Upload-Benutzer löschen")

    def logout_machine(self) -> None:
        key_id = self.s.abs_upload_key_id

        def work(_r):
            with self.tab._client() as c:
                try:
                    c.delete_api_key(key_id)
                except AbsError as e:
                    log.warning("Upload-Schlüssel nicht gelöscht: %s", e)
                return c.api_keys(self.user["id"]) if self.user else []

        def done(keys):
            self.keys = keys
            self._forget_local()
            self._show_user()
            self.tab.status.emit("Upload-Benutzer auf diesem Rechner abgemeldet")

        self._bg(work, done, "Abmelden")

    # -- Upload-Adresse -----------------------------------------------------
    def check_address(self) -> None:
        url = abs_api.normalize_url(self.addr.text())
        if not url:  # leer = über die Hauptadresse
            self.tab._save(abs_upload_url="", abs_upload_cert_sha256="")
            set_info(self.addr_label, "keine – Uploads laufen über die Hauptadresse")
            self.tab.set_route(None)
            return
        if abs_api.is_plain_http(url) and url != self.s.abs_upload_url and QMessageBox.warning(
                self, "Unverschlüsselte Upload-Adresse",
                "Die Upload-Adresse beginnt mit http:// – NICHT verschlüsselt.\n\nBei jedem Upload geht der Schlüssel "
                "des Upload-Benutzers im Klartext mit, ebenso die Hörbücher. Im Heimnetz oder per VPN vertretbar; "
                "über das offene Internet nicht.\n\nTrotzdem verwenden?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if url != self.s.abs_upload_url:
            self.tab._save(abs_upload_url=url, abs_upload_cert_sha256="")
        self.addr.setText(url)
        s = self.s

        def work(_r):
            try:
                abs_api.verify_setting(url, s.abs_upload_cert_sha256, timeout=5)
            except (UntrustedCertificate, CertificateChanged) as e:
                return "cert", e
            except AbsError as e:
                return "fail", str(e)
            if not get_abs_upload_key(s):
                return "nokey", ""
            ok, detail = check_upload_address(s)
            return ("ok", "") if ok else ("fail", detail)

        def done(result):
            kind, value = result
            if kind == "cert":
                if confirm_certificate(self, value):
                    self.tab._save(abs_upload_cert_sha256=value.info.sha256)
                    self.check_address()
                else:
                    set_info(self.addr_label, theme.status_html("error", "Zertifikat nicht bestätigt"))
                return
            if kind == "nokey":
                set_info(self.addr_label, "gespeichert – erreichbar; zum Prüfen erst den Upload-Benutzer einrichten")
                return
            ok = kind == "ok"
            set_info(self.addr_label,
                     theme.status_html("ok", "derselbe Server, Upload erlaubt – Uploads laufen darüber") if ok
                     else theme.status_html("warning", "gespeichert, aber gerade nicht nutzbar – Details im Tooltip"))
            if not ok:
                self.addr_label.setToolTip(value)
            self.tab.set_route(ok)

        self._bg(work, done, "Upload-Adresse")


class LoginDialog(QDialog):
    """Benutzername und Passwort für die einmalige Anmeldung (Passwort wird nicht gespeichert)."""

    def __init__(self, url: str, user: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bei Audiobookshelf anmelden")
        form = form_layout(self)
        info = QLabel(f"Server: <b>{url}</b><br>Das Passwort wird nur für diese Anmeldung benutzt und nicht "
                      "gespeichert. tv2m4b legt damit einen eigenen API-Schlüssel „tv2m4b“ an (sichtbar und "
                      "sperrbar in Audiobookshelf unter Einstellungen → API-Schlüssel). Nötig ist ein Konto "
                      "mit <b>Admin-Rechten</b>.")
        info.setWordWrap(True)
        info.setMinimumWidth(380)
        form.addRow(info)
        self.user = QLineEdit(user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Benutzername:", self.user)
        form.addRow("Passwort:", self.password)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Anmelden")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        (self.password if user else self.user).setFocus()


class CreateLibraryDialog(QDialog):
    """Neue Hörbuch-Bibliothek: Name und Ordner auf dem Server (Ordnerwahl über die ABS-API).

    ``list_dirs(pfad) -> (unterordner, posix)`` läuft im Hintergrund. Liegt der gewählte
    Ordner in einer vorhandenen Bibliothek (oder umgekehrt), ist „Anlegen“ gesperrt.

    ``create(name, pfad)`` legt die Bibliothek an (im Hintergrund, beim Klick auf „Anlegen“).
    Scheitert das – z. B. weil der Server dort nicht schreiben darf –, bleibt der Dialog offen
    und zeigt den Grund, damit man gleich einen anderen Ordner wählen kann. Ergebnis von
    ``create`` danach in ``created``.
    """

    def __init__(self, list_dirs, libraries: list[Library], parent=None, create=None):
        super().__init__(parent)
        self._create = create
        self.created = None
        self.setWindowTitle("Bibliothek für tv2m4b anlegen")
        self.resize(560, 520)
        self._list_dirs = list_dirs
        self.libraries = libraries
        self.current = ""  # "" = oberste Ebene
        self.posix = True
        lay = QVBoxLayout(self)
        form = form_layout()
        self.name = QLineEdit("tv2m4b")
        form.addRow("Name:", self.name)
        lay.addLayout(form)
        hint = QLabel("Ordner auf dem Server wählen (Doppelklick öffnet einen Ordner). Der Ordner der Bibliothek "
                      "wird angelegt, falls er fehlt. Wähle einen Ort, an dem der Server Hörbücher dauerhaft "
                      "speichert.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.up_btn = QPushButton("Übergeordneter Ordner")
        self.up_btn.clicked.connect(self.go_up)
        self.path_label = QLabel()
        row.addWidget(self.up_btn)
        row.addWidget(self.path_label, 1)
        lay.addLayout(row)
        self.dirs = QListWidget()
        self.dirs.itemDoubleClicked.connect(lambda it: self.open_dir(it.data(Qt.ItemDataRole.UserRole)))
        lay.addWidget(self.dirs, 1)
        form2 = form_layout()
        self.subdir = QLineEdit("tv2m4b")
        self.subdir.setPlaceholderText("leer = den angezeigten Ordner selbst verwenden")
        self.subdir.textChanged.connect(self._update_result)
        form2.addRow("Neuer Unterordner:", self.subdir)
        self.result_label = info_label()
        form2.addRow("Ordner der Bibliothek:", self.result_label)
        lay.addLayout(form2)
        self.conflict = QLabel()
        self.conflict.setWordWrap(True)  # im Dialog (ohne dehnbare Tabelle daneben) unproblematisch
        self.conflict.setMinimumHeight(self.conflict.fontMetrics().lineSpacing() * 3)
        self.conflict.setStyleSheet(f"color: {theme.tokens().danger};")
        lay.addWidget(self.conflict)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Bibliothek anlegen")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.name.textChanged.connect(self._update_result)
        self.open_dir("")

    def _pm(self):
        return abs_api._pathmod(self.posix)

    def folder_path(self) -> str:
        """Ergebnis: angezeigter Ordner + optionaler neuer Unterordner."""
        sub = self.subdir.text().strip().strip("/\\")
        if not self.current:
            return ("/" + sub) if sub and self.posix else ""
        return self._pm().join(self.current, sub) if sub else self.current

    def open_dir(self, path: str) -> None:
        self.path_label.setText("wird geladen …")
        self.dirs.clear()

        def done(result):
            dirs, posix = result
            self.current, self.posix = path, posix
            self.path_label.setText(path or "(oberste Ebene)")
            self.up_btn.setEnabled(bool(path))
            self.dirs.clear()
            for d in dirs:
                self.dirs.addItem(self._pm().basename(d.rstrip("/\\")) or d)
                self.dirs.item(self.dirs.count() - 1).setData(Qt.ItemDataRole.UserRole, d)
            self._update_result()

        run_in_background(lambda _r: self._list_dirs(path), done,
                          lambda m: (self.path_label.setText(path or "(oberste Ebene)"),
                                     QMessageBox.warning(self, "Audiobookshelf", m)))

    def go_up(self) -> None:
        if not self.current:
            return
        parent = self._pm().dirname(self.current.rstrip("/\\"))
        # „/“ bzw. ein Laufwerk („C:\“) ist die oberste Ebene – dort zeigt ABS dieselbe Liste wie ohne Pfad
        self.open_dir("" if parent in ("", "/", self.current) or parent.rstrip("\\/").endswith(":") else parent)

    def accept(self) -> None:
        """„Bibliothek anlegen“: auf dem Server anlegen; bei Fehler offen bleiben."""
        if self._create is None:
            super().accept()
            return
        name, path = self.name.text().strip(), self.folder_path()
        self.ok.setEnabled(False)
        self.ok.setText("Wird angelegt …")
        self.conflict.setText("")

        def done(result):
            self.created = result
            QDialog.accept(self)

        def failed(msg):
            self.ok.setText("Bibliothek anlegen")
            self.conflict.setText(f"Der Server konnte die Bibliothek in „{path}“ nicht anlegen – bitte einen "
                                  "anderen Ordner wählen (Erklärung im Meldungsfenster).")
            self._update_result(keep_error=True)
            QMessageBox.warning(self, "Bibliothek anlegen", abs_api.explain_library_error(msg, path))

        run_in_background(lambda _r: self._create(name, path), done, failed)

    def _update_result(self, *_, keep_error: bool = False):
        path = self.folder_path()
        set_info(self.result_label, f"<b>{path}</b>" if path else "– bitte einen Ordner wählen –")
        clash = abs_api.folder_conflicts(path, self.libraries, self.posix) if path else []
        if keep_error and not clash:  # Fehlermeldung des Servers stehen lassen, Knopf wieder freigeben
            self.ok.setEnabled(bool(path) and bool(self.name.text().strip()))
            return
        self.conflict.setText(
            "Dieser Ordner überschneidet sich mit einer vorhandenen Bibliothek: " + "; ".join(clash)
            + ". Hörbücher erschienen sonst doppelt – bitte einen anderen Ordner wählen." if clash else "")
        self.ok.setEnabled(bool(path) and not clash and bool(self.name.text().strip()))


class RecreateDialog(QDialog):
    """Hörbücher, die nur durch Löschen und neu Anlegen ersetzt werden können – einzeln freigeben."""

    def __init__(self, items: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Löschen und neu anlegen?")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        warn = QLabel("<b>Diese Hörbücher lassen sich auf dem Server nicht an Ort und Stelle ersetzen.</b><br>"
                      "Sie können nur gelöscht und neu angelegt werden. Dabei gehen <b>Hörfortschritt, Lesezeichen "
                      "und Hördaten</b> in Audiobookshelf verloren.<br><br>Haken setzen = für dieses Hörbuch "
                      "zulassen. Ohne Haken bleibt es auf dem Server, wie es ist.")
        theme.banner(warn, "warning")
        lay.addWidget(warn)
        self.list = QListWidget()
        self.list.setItemDelegate(CheckBoxDelegate(self.list))
        for p in items:
            it = QListWidgetItem(f"{p.name}\n    auf dem Server: {p.item.get('relPath', '?')} ({p.reason})")
            it.setData(Qt.ItemDataRole.UserRole, p.name)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        bb = QDialogButtonBox()
        self.ok = bb.addButton("Weiter", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def approved(self) -> set[str]:
        return {self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked}


class AbsTab(QWidget):
    status = Signal(str)
    settings_saved = Signal(object)
    releases_changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self._libraries: list[Library] = []
        self._filling = False
        self._busy = False
        self._items: list[dict] | None = None  # Hörbücher der Zielbibliothek (letzter Abgleich)
        self._metas: dict[tuple[str, float], abs_sync.BookMeta] = {}  # (Name, mtime) → Metadaten
        self._plan: list[abs_sync.PlanItem] = []
        self._cancel = threading.Event()
        self._running = False
        self._route: UploadRoute | None = None  # letzte Prüfung des Upload-Weges
        self._direct_ok: bool | None = None  # Upload-Adresse erreichbar? (None = nicht geprüft)
        layout = QVBoxLayout(self)

        self.http_band = theme.banner(QLabel(HTTP_WARNING), "danger")
        layout.addWidget(self.http_band)

        # --- Server ---------------------------------------------------------
        g = QGroupBox("Server")
        f = form_layout(g)
        row = QHBoxLayout()
        self.url = QLineEdit(settings.abs_url)
        self.url.setPlaceholderText("z. B. https://abs.example.org oder http://192.168.1.10:13378")
        self.url.textChanged.connect(self._url_edited)
        self.check_btn = theme.with_icon(QPushButton("Verbindung prüfen"), "test")
        self.check_btn.clicked.connect(self.check_connection)
        row.addWidget(self.url, 1)
        row.addWidget(self.check_btn)
        f.addRow("Adresse:", row)
        self.server_label = info_label("–")
        f.addRow("Server:", self.server_label)
        self.cert_label = info_label("–")
        f.addRow("Zertifikat:", self.cert_label)
        layout.addWidget(g)

        # --- Anmeldung ------------------------------------------------------
        g = QGroupBox("Anmeldung")
        f = form_layout(g)
        self.login_label = info_label()
        f.addRow("Status:", self.login_label)
        row = QHBoxLayout()
        self.login_btn = theme.with_icon(QPushButton("Anmelden …"), "login")
        self.login_btn.clicked.connect(self.login)
        self.logout_btn = QPushButton("Abmelden")
        self.logout_btn.setToolTip("Den API-Schlüssel von tv2m4b auf dem Server löschen und hier vergessen")
        self.logout_btn.clicked.connect(self.logout)
        self.keyring = QCheckBox("API-Schlüssel im macOS-Schlüsselbund speichern (sonst in der INI-Datei)")
        self.keyring.setChecked(settings.abs_use_keyring)
        self.keyring.setToolTip("Gilt für die nächste Anmeldung")
        row.addWidget(self.login_btn)
        row.addWidget(self.logout_btn)
        row.addStretch(1)
        f.addRow("", row)
        f.addRow("", self.keyring)
        row = QHBoxLayout()
        self.upload_btn = theme.with_icon(QPushButton("Upload-User erzeugen …"), "user")
        self.upload_btn.setToolTip("Eingeschränkten Upload-Benutzer und Upload-Adresse einrichten (für Hörbücher über "
                                   "100 MB hinter Cloudflare)")
        self.upload_btn.clicked.connect(self.open_upload_user)
        self.upload_dot = QLabel("●")
        self.upload_dot.setStyleSheet("font-size: 16px;")
        self.upload_state = info_label()
        row.addWidget(self.upload_btn)
        row.addWidget(self.upload_dot)
        row.addWidget(self.upload_state, 1)
        f.addRow("", row)
        hint = theme.hint(QLabel("Für Hörbücher über 100 MB, wenn der Server hinter Cloudflare läuft – Cloudflare "
                                 "lässt größere Uploads nicht durch."))
        hint.setMinimumWidth(1)
        f.addRow("", hint)
        layout.addWidget(g)

        # --- Bibliothek -----------------------------------------------------
        g = QGroupBox("Bibliothek")
        f = form_layout(g)
        row = QHBoxLayout()
        self.library = QComboBox()
        self.library.setMinimumContentsLength(18)
        self.library.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.library.activated.connect(self._library_chosen)
        self.reload_btn = theme.with_icon(QPushButton("Neu laden"), "refresh")
        self.reload_btn.clicked.connect(self.load_libraries)
        self.create_btn = theme.with_icon(QPushButton("Bibliothek anlegen …"), "plus")
        self.create_btn.clicked.connect(self.create_library)
        row.addWidget(self.library, 1)
        row.addWidget(self.reload_btn)
        row.addWidget(self.create_btn)
        f.addRow("Ziel:", row)
        self.library_info = theme.hint(info_label())
        f.addRow("", self.library_info)
        layout.addWidget(g)

        # --- Freigaben ------------------------------------------------------
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Datei", "Freigabe", "Zustand", "Größe"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(C_NAME, QHeaderView.ResizeMode.Stretch)
        for c in (C_RELEASE, C_STATE, C_SIZE):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setItemDelegateForColumn(C_RELEASE, CheckBoxDelegate(self.table))
        self.table.itemChanged.connect(self._item_changed)
        layout.addWidget(self.table, 1)
        self.empty = theme.EmptyState(self.table, "headphones", "Keine Hörbücher im Archiv",
                                      "Sobald Hörbücher fertig sind, lassen sie sich hier freigeben und übertragen.")
        bar = QHBoxLayout()
        self.compare_btn = theme.with_icon(QPushButton("Abgleichen"), "sync")
        self.compare_btn.setToolTip("Hörbücher der Bibliothek abfragen und zeigen, was zu tun ist")
        self.compare_btn.clicked.connect(self.compare)
        self.transfer_btn = theme.primary(QPushButton("Freigegebene übertragen"), "upload")
        self.transfer_btn.setToolTip("Neue hochladen, geänderte an Ort und Stelle ersetzen (Hörfortschritt bleibt); "
                                     "Metadaten, Kapitel und Cover aus der Datei setzen")
        self.transfer_btn.clicked.connect(self.transfer)
        self.cancel_btn = QPushButton("Abbrechen")
        self.cancel_btn.clicked.connect(self._cancel.set)
        self.cancel_btn.setEnabled(False)
        self.summary = theme.set_role(QLabel(), "count")
        self.summary.setMinimumWidth(1)  # lange Texte dürfen das Fenster nicht verbreitern
        for w in (self.compare_btn, self.transfer_btn, self.cancel_btn):
            bar.addWidget(w)
        bar.addWidget(self.summary, 1)
        layout.addLayout(bar)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self._show_state()
        self.refresh()

    # -- Einstellungen ---------------------------------------------------
    def update_settings(self, s: Settings) -> None:
        if (s.abs_url, s.abs_library_id) != (self.settings.abs_url, self.settings.abs_library_id):
            self._items = None  # anderer Server bzw. andere Bibliothek → alter Abgleich gilt nicht
        self.settings = s
        self._show_state()
        self.refresh()

    def _save(self, **changes) -> Settings:
        """Einstellungen ändern, in die INI schreiben und an alle Reiter verteilen."""
        s = replace(self.settings, **changes)
        save_settings(s)
        self.settings = s
        self.settings_saved.emit(s)
        self._show_state()
        return s

    def logged_in(self) -> bool:
        return bool(self.settings.abs_url and get_abs_key(self.settings))

    def _show_state(self) -> None:
        """Anzeige aus den Einstellungen nachführen (ohne Server-Zugriff)."""
        s = self.settings
        self.http_band.setVisible(abs_api.is_plain_http(self.url.text() or s.abs_url))
        if s.abs_cert_sha256:
            set_info(self.cert_label, f"nicht anerkannt, von dir bestätigt – SHA-256:\n{two_lines(s.abs_cert_sha256)}")
        logged = self.logged_in()
        set_info(self.login_label, theme.status_html("ok", f"angemeldet als <b>{s.abs_user}</b> (API-Schlüssel von "
                                                           "tv2m4b)") if logged
                                 else "nicht angemeldet")
        self.login_btn.setText("Neu anmelden …" if logged else "Anmelden …")
        self.logout_btn.setEnabled(logged)
        for w in (self.reload_btn, self.create_btn, self.library):
            w.setEnabled(logged and not self._busy and not self._running)
        ready = logged and bool(s.abs_library_id) and not self._busy and not self._running
        if hasattr(self, "compare_btn"):
            self.compare_btn.setEnabled(ready)
            self.transfer_btn.setEnabled(ready)
        self._show_upload_state()
        if s.abs_library_id:
            if self.library.findData(s.abs_library_id) < 0:
                self.library.addItem(s.abs_library_name or s.abs_library_id, s.abs_library_id)
            self.library.setCurrentIndex(self.library.findData(s.abs_library_id))
            set_info(self.library_info, f"Ordner: {s.abs_folder_path or '?'}")
        elif not logged:
            set_info(self.library_info, "Nach der Anmeldung wählbar.")

    def upload_user_ready(self) -> bool:
        return bool(self.settings.abs_upload_key_id and get_abs_upload_key(self.settings))

    def _show_upload_state(self) -> None:
        """Anzeige neben „Upload-User erzeugen“: grün = eingerichtet und Upload-Adresse wird benutzt."""
        s = self.settings
        self.upload_btn.setEnabled(self.logged_in() and not self._busy and not self._running)
        if not self.upload_user_ready():
            self.upload_dot.setVisible(False)
            set_info(self.upload_state, "")
            return
        self.upload_dot.setVisible(True)
        if s.abs_upload_url and self._direct_ok:
            color, text = theme.tokens().success, f"Upload-Benutzer {s.abs_upload_user} aktiv – Uploads über {s.abs_upload_url}"
        elif s.abs_upload_url:
            color = theme.tokens().text_secondary
            text = (f"Upload-Benutzer {s.abs_upload_user} – Upload-Adresse "
                    + ("noch nicht geprüft" if self._direct_ok is None else "gerade nicht erreichbar"))
        else:
            color, text = theme.tokens().text_secondary, f"Upload-Benutzer {s.abs_upload_user} – keine Upload-Adresse (über Hauptadresse)"
        self.upload_dot.setStyleSheet(f"font-size: 16px; color: {color};")
        set_info(self.upload_state, text)

    def set_route(self, direct_ok: bool | None) -> None:
        self._direct_ok = direct_ok
        self._show_upload_state()

    def open_upload_user(self) -> None:
        if not self.logged_in():
            return
        UploadUserDialog(self).exec()
        self._show_upload_state()

    def _check_route(self, c: AbsClient) -> UploadRoute:
        """Upload-Weg bestimmen (im Hintergrund): Cloudflare davor? Upload-Adresse erreichbar?"""
        s = self.settings
        cf = bool(c.status().get("behindCloudflare"))
        direct, detail = check_upload_address(s) if (s.abs_upload_url and get_abs_upload_key(s)) else (False, "")
        return UploadRoute(s, cf, direct, detail)

    def _url_edited(self, text: str) -> None:
        self.http_band.setVisible(abs_api.is_plain_http(text))
        set_info(self.server_label, "–" if abs_api.normalize_url(text) != self.settings.abs_url else self.server_label.text())

    def _client(self) -> AbsClient:
        """Angemeldeter Client (im Hintergrund-Thread aufrufen – prüft das Zertifikat)."""
        s = self.settings
        return AbsClient.connect(s.abs_url, get_abs_key(s), s.abs_cert_sha256)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.check_btn.setEnabled(not busy)
        self.login_btn.setEnabled(not busy)
        self._show_state()

    # -- Verbindung prüfen -----------------------------------------------
    def check_connection(self, *_, then=None) -> None:
        """Adresse übernehmen, Erreichbarkeit/Version/Zertifikat prüfen; ``then()`` nach Erfolg."""
        url = abs_api.normalize_url(self.url.text())
        if not url:
            QMessageBox.information(self, "Audiobookshelf", "Bitte die Adresse des Servers eingeben.")
            return
        if abs_api.is_plain_http(url) and QMessageBox.warning(
                self, "Unverschlüsselte Verbindung",
                "Die Adresse beginnt mit http:// – die Verbindung ist NICHT verschlüsselt.\n\n"
                "API-Schlüssel und Hörbücher gehen im Klartext über das Netz. Im Internet kann sie jeder auf "
                "dem Weg mitlesen; vertretbar ist das höchstens im eigenen Heimnetz.\n\n"
                "Trotzdem unverschlüsselt verbinden?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if url != self.settings.abs_url:
            self._adopt_url(url)
        pinned = self.settings.abs_cert_sha256
        self.url.setText(url)
        self._set_busy(True)
        self.status.emit(f"Audiobookshelf: prüfe {url} …")

        def work(_r):
            try:
                with AbsClient.connect(url, pinned_sha256=pinned, timeout=15) as c:
                    return "ok", c.status(), abs_api.probe_certificate(url)
            except (UntrustedCertificate, CertificateChanged) as e:  # Objekt (nicht nur Text) zurückgeben
                return "cert", e, None

        def done(result):
            self._set_busy(False)
            kind, value, cert = result
            if kind == "cert":
                self._ask_certificate(value, then)
                return
            ver = value.get("serverVersion", "?")
            set_info(self.server_label, theme.status_html("ok", "") + f"Audiobookshelf {ver} erreichbar"
                                      + ("" if value.get("isInit", True) else " – noch nicht eingerichtet!"))
            if cert is None:
                set_info(self.cert_label, "– (unverschlüsselt)")
            elif cert.trusted:
                set_info(self.cert_label, theme.status_html("ok", "gültig (von einer anerkannten Stelle bestätigt)"))
                if self.settings.abs_cert_sha256:  # inzwischen anerkannt → Bestätigung nicht mehr nötig
                    self._save(abs_cert_sha256="")
            else:
                set_info(self.cert_label, f"nicht anerkannt, von dir bestätigt – SHA-256:\n{two_lines(cert.sha256)}")
            self.status.emit(f"Audiobookshelf {ver} erreichbar")
            if then:
                then()

        def failed(msg):
            self._set_busy(False)
            set_info(self.server_label, theme.status_html("error", "nicht erreichbar bzw. Fehler – Details im "
                                                                   "Meldungsfenster"))
            self.server_label.setToolTip(msg)
            QMessageBox.warning(self, "Audiobookshelf", msg)

        run_in_background(work, done, failed)

    def _adopt_url(self, url: str) -> None:
        """Neue Server-Adresse: Anmeldung, Zertifikat und Bibliothek gehören zur alten → zurücksetzen."""
        old = self.settings
        if old.abs_url and get_abs_key(old):
            set_abs_key(old, "")  # Schlüssel der alten Adresse hier vergessen (auf dem Server bleibt er)
        self.library.clear()
        self._libraries = []
        if old.abs_url and get_abs_upload_key(old):
            set_abs_upload_key(old, "")  # Upload-Schlüssel gehört ebenfalls zum alten Server
        self._direct_ok = None
        self._save(abs_url=url, abs_user=old.abs_user, abs_api_key_ini="", abs_api_key_id="", abs_cert_sha256="",
                   abs_library_id="", abs_library_name="", abs_folder_id="", abs_folder_path="",
                   abs_upload_user="", abs_upload_user_id="", abs_upload_key_id="", abs_upload_key_ini="",
                   abs_upload_url="", abs_upload_cert_sha256="")
        set_info(self.server_label, "–")
        set_info(self.cert_label, "–")

    def _ask_certificate(self, err, then=None) -> None:
        """Nicht anerkanntes oder geändertes Zertifikat zur Bestätigung zeigen."""
        info = err.info
        if confirm_certificate(self, err):
            self._save(abs_cert_sha256=info.sha256)
            self.check_connection(then=then)
        else:
            set_info(self.cert_label, theme.status_html("error", "nicht bestätigt – SHA-256:")
                     + "<br>" + two_lines(info.sha256).replace("\n", "<br>"))

    # -- Anmeldung ---------------------------------------------------------
    def login(self) -> None:
        """Erst Verbindung prüfen (Zertifikat!), dann Benutzername/Passwort abfragen."""
        self.check_connection(then=self._login_dialog)

    def _login_dialog(self) -> None:
        s = self.settings
        dlg = LoginDialog(s.abs_url, s.abs_user, self)
        if not dlg.exec():
            return
        user, pw = dlg.user.text().strip(), dlg.password.text()
        dlg.password.clear()
        if not user or not pw:
            QMessageBox.information(self, "Audiobookshelf", "Bitte Benutzername und Passwort eingeben.")
            return
        old_key_id = s.abs_api_key_id if self.logged_in() else ""
        self._set_busy(True)

        def work(_r):
            result = abs_api.login_and_create_key(s.abs_url, user, pw, s.abs_cert_sha256)
            if old_key_id:  # neu angemeldet → alten Schlüssel aufräumen
                try:
                    with AbsClient.connect(s.abs_url, result["key"], s.abs_cert_sha256) as c:
                        c.delete_api_key(old_key_id)
                except AbsError as e:
                    log.warning("Alter API-Schlüssel nicht gelöscht: %s", e)
            return result

        def done(result):
            self._set_busy(False)
            s2 = replace(self.settings, abs_use_keyring=self.keyring.isChecked())
            where = set_abs_key(s2, result["key"])
            self._save(abs_use_keyring=s2.abs_use_keyring, abs_api_key_ini=s2.abs_api_key_ini,
                       abs_api_key_id=result["key_id"], abs_user=result["username"])
            self.status.emit(f"Bei Audiobookshelf angemeldet als {result['username']} "
                             f"(Schlüssel {'im Schlüsselbund' if where == 'keyring' else 'in der INI-Datei'})")
            self.load_libraries()

        def failed(msg):
            self._set_busy(False)
            QMessageBox.warning(self, "Anmeldung", msg)

        run_in_background(work, done, failed)

    def logout(self) -> None:
        if QMessageBox.question(self, "Abmelden", "Den API-Schlüssel von tv2m4b auf dem Server löschen und hier "
                                "vergessen?\n\nFreigaben und die gewählte Bibliothek bleiben erhalten.") \
                != QMessageBox.StandardButton.Yes:
            return
        s = self.settings
        key_id = s.abs_api_key_id

        def work(_r):
            if key_id:
                with self._client() as c:
                    c.delete_api_key(key_id)

        def forget(msg: str = ""):
            s2 = replace(self.settings)
            set_abs_key(s2, "")
            self._save(abs_api_key_ini=s2.abs_api_key_ini, abs_api_key_id="")
            self.status.emit("Bei Audiobookshelf abgemeldet")
            if msg:
                QMessageBox.warning(self, "Abmelden", "Hier abgemeldet, aber der Schlüssel konnte auf dem Server "
                                    f"nicht gelöscht werden:\n{msg}\n\nBitte in Audiobookshelf unter Einstellungen → "
                                    "API-Schlüssel den Schlüssel „tv2m4b …“ löschen.")

        run_in_background(work, lambda _r: forget(), forget)

    # -- Bibliotheken ------------------------------------------------------
    def load_libraries(self) -> None:
        if not self.logged_in():
            return
        self._set_busy(True)

        def done(libs):
            self._set_busy(False)
            self._libraries = libs
            self._fill_libraries()

        def failed(msg):
            self._set_busy(False)
            QMessageBox.warning(self, "Audiobookshelf", msg)

        def work(_r):
            with self._client() as c:
                return c.libraries()

        run_in_background(work, done, failed)

    def book_libraries(self) -> list[Library]:
        return [lib for lib in self._libraries if lib.media_type == "book"]

    def _fill_libraries(self) -> None:
        s = self.settings
        self.library.clear()
        self.library.addItem("– bitte wählen –", "")
        for lib in self.book_libraries():
            self.library.addItem(f"{lib.name}  ({', '.join(f.path for f in lib.folders)})", lib.id)
        idx = self.library.findData(s.abs_library_id) if s.abs_library_id else 0
        if s.abs_library_id and idx < 0:
            QMessageBox.warning(self, "Audiobookshelf", f"Die gewählte Bibliothek „{s.abs_library_name}“ gibt es auf "
                                "dem Server nicht mehr. Bitte eine andere wählen.")
            self._save(abs_library_id="", abs_library_name="", abs_folder_id="", abs_folder_path="")
            idx = 0
        self.library.setCurrentIndex(max(0, idx))
        self._update_library_info()

    def _update_library_info(self) -> None:
        own = [lib for lib in self.book_libraries() if "tv2m4b" in lib.name.casefold()]
        parts = []
        if self.settings.abs_library_id:
            parts.append(f"Ordner: {self.settings.abs_folder_path}")
        if not own:
            parts.append("Empfehlung: eine <b>eigene Bibliothek</b> für tv2m4b anlegen –<br>"
                         "dann bleiben die Hörbücher aus der Mediathek von deinen übrigen getrennt.")
        lib = next((x for x in self._libraries if x.id == self.settings.abs_library_id), None)
        if lib and len(lib.folders) > 1:
            parts.append(f"Die Bibliothek hat {len(lib.folders)} Ordner – tv2m4b lädt in den ersten.")
        set_info(self.library_info, "<br>".join(parts))

    def _library_chosen(self, _index: int) -> None:
        lib_id = self.library.currentData()
        lib = next((x for x in self._libraries if x.id == lib_id), None)
        if lib is None:
            self._save(abs_library_id="", abs_library_name="", abs_folder_id="", abs_folder_path="")
        else:
            folder = lib.folders[0] if lib.folders else None
            self._save(abs_library_id=lib.id, abs_library_name=lib.name, abs_folder_id=folder.id if folder else "",
                       abs_folder_path=folder.path if folder else "")
            self.status.emit(f"Audiobookshelf-Ziel: Bibliothek „{lib.name}“")
            self._grant_upload_user(lib.id)
        self._update_library_info()

    def _grant_upload_user(self, library_id: str) -> None:
        """Neue Zielbibliothek → Upload-Benutzer darf auch dorthin hochladen (ergänzend, im Hintergrund)."""
        name = self.settings.abs_upload_user
        if not (name and self.upload_user_ready()):
            return

        def work(_r):
            with self._client() as c:
                user = c.find_user(name)
                if user:
                    c.grant_upload(user, [library_id])

        run_in_background(work, None, lambda m: log.warning("Upload-Benutzer: Bibliothek nicht ergänzt: %s", m))

    def create_library(self) -> None:
        if not self.logged_in():
            return
        s = self.settings

        def list_dirs(path):
            with AbsClient.connect(s.abs_url, get_abs_key(s), s.abs_cert_sha256) as c:
                return c.directories(path)

        def create(name, path):  # läuft im Hintergrund, aus dem Dialog heraus
            with AbsClient.connect(s.abs_url, get_abs_key(s), s.abs_cert_sha256) as c:
                return c.create_library(name, path), c.libraries()

        dlg = CreateLibraryDialog(list_dirs, self._libraries, self, create=create)
        if not dlg.exec() or dlg.created is None:
            return
        lib, libs = dlg.created
        self._libraries = libs
        folder = lib.folders[0] if lib.folders else None
        self._save(abs_library_id=lib.id, abs_library_name=lib.name, abs_folder_id=folder.id if folder else "",
                   abs_folder_path=folder.path if folder else "")
        self._fill_libraries()
        self.status.emit(f"Bibliothek „{lib.name}“ angelegt ({self.settings.abs_folder_path}) und als Ziel gewählt")

    # -- Freigaben ---------------------------------------------------------
    def releases(self) -> ReleaseStore:
        return ReleaseStore(self.settings.archive_path)

    def files(self) -> list[Path]:
        p = self.settings.archive_path
        return sorted(p.glob("*.m4b"), key=lambda f: f.stat().st_mtime, reverse=True) if p.exists() else []

    def meta(self, f: Path) -> abs_sync.BookMeta:
        """Metadaten einer Datei (zwischengespeichert, solange sie sich nicht ändert)."""
        key = (f.name, f.stat().st_mtime)
        if key not in self._metas:
            self._metas[key] = abs_sync.read_meta(f)
        return self._metas[key]

    def make_plan(self, items: list[dict] | None) -> list[abs_sync.PlanItem]:
        files = self.files()
        store = self.releases()
        released = store.released(TARGET)
        records = {f.name: store.record(f.name, TARGET) for f in files}
        metas = {}
        if items is not None:
            for f in files:
                try:
                    metas[f.name] = self.meta(f)
                except Exception as e:  # defekte Datei: ohne erwarteten Pfad weiter
                    log.warning("Metadaten von %s nicht lesbar: %s", f.name, e)
        limit = self._route.limit_mb if self._route is not None else None
        return abs_sync.build_plan(files, released, records, items, metas, limit)

    def refresh(self) -> None:
        """Tabelle aus Archiv, Freigaben und letztem Abgleich (ohne Serverzugriff) neu aufbauen."""
        try:
            self._plan = self.make_plan(self._items)
        except OSError as e:  # Datei verschwand während des Lesens
            log.warning("Abgleichsplan: %s", e)
            return
        self._filling = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self._plan))
        warn = theme.color("warning")
        for r, p in enumerate(self._plan):
            name = QTableWidgetItem(p.name)
            check = QTableWidgetItem()
            state = QTableWidgetItem(p.text)
            if p.path is not None:
                name.setData(Qt.ItemDataRole.UserRole, p.name)
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                               | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Unchecked if p.action == "not_released" else Qt.CheckState.Checked)
                check.setToolTip("Für Audiobookshelf freigeben (geprüft und fertig)")
            else:  # nur auf dem Server
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                name.setForeground(theme.color("text_secondary"))
            if p.action in ("not_released", "server_only"):
                state.setForeground(theme.color("text_secondary"))
            elif p.action in ("recreate", "too_big"):
                state.setForeground(warn)
                state.setToolTip("Auf dem Server nicht an Ort und Stelle ersetzbar – beim Übertragen wird einzeln "
                                 "gefragt (Hörfortschritt ginge verloren).")
            for c, it in ((C_NAME, name), (C_RELEASE, check), (C_STATE, state),
                          (C_SIZE, QTableWidgetItem(format_size(p.size)))):
                self.table.setItem(r, c, it)
        self.table.setSortingEnabled(True)
        self._filling = False
        self._update_summary()

    def _update_summary(self) -> None:
        count = {}
        for p in self._plan:
            count[p.action] = count.get(p.action, 0) + 1
        local = sum(1 for p in self._plan if p.path is not None)
        rel = local - count.get("not_released", 0)
        if not self.settings.abs_library_id:
            text = f"{rel} von {local} freigegeben · erst Anmeldung und Bibliothek einrichten"
        elif self._items is None:
            text = f"{rel} von {local} freigegeben · noch nicht abgeglichen"
        else:
            todo = count.get("new", 0) + count.get("update", 0)
            text = f"{rel} von {local} freigegeben · {todo} zu übertragen"
            if count.get("recreate"):
                text += f" · {count['recreate']} nur durch Löschen und neu Anlegen"
            if count.get("too_big"):
                text += f" · {count['too_big']} warten (zu groß für Cloudflare)"
            text += f" · {len(self._items)} in der Bibliothek"
        self.summary.setText(text)
        self.summary.setToolTip(text)

    # -- Abgleich ------------------------------------------------------------
    def compare(self) -> None:
        """Hörbücher der Zielbibliothek abfragen und den Plan zeigen."""
        if not (self.logged_in() and self.settings.abs_library_id):
            return
        lib_id = self.settings.abs_library_id
        self._set_busy(True)
        self.status.emit("Audiobookshelf: Abgleich läuft …")

        def work(_r):
            with self._client() as c:
                return c.library_items(lib_id), self._check_route(c)

        def done(result):
            self._set_busy(False)
            self._items, self._route = result
            self.set_route(self._route.direct_ok if self.settings.abs_upload_url else None)
            self.refresh()
            self.status.emit("Audiobookshelf: " + self.summary.text())

        def failed(msg):
            self._set_busy(False)
            QMessageBox.warning(self, "Audiobookshelf", msg)

        run_in_background(work, done, failed)

    def transfer(self) -> None:
        """Erst frisch abgleichen, Löschen-und-neu-Anlegen einzeln bestätigen lassen, dann übertragen."""
        if not (self.logged_in() and self.settings.abs_library_id):
            return
        if not self.releases().released(TARGET) & {f.name for f in self.files()}:
            QMessageBox.information(self, "Audiobookshelf", "Es sind keine Hörbücher für Audiobookshelf freigegeben."
                                    "\n\nFreigeben: Haken in der Spalte „Freigabe“ (hier oder im Archiv, Spalte ABS).")
            return
        lib_id = self.settings.abs_library_id
        self._set_busy(True)

        def work(_r):
            with self._client() as c:
                return c.library_items(lib_id), self._check_route(c)

        def planned(result):
            self._set_busy(False)
            self._items, self._route = result
            self.set_route(self._route.direct_ok if self.settings.abs_upload_url else None)
            self.refresh()
            recreate = [p for p in self._plan if p.action == "recreate"]
            approved: set[str] = set()
            if recreate:
                dlg = RecreateDialog(recreate, self)
                if not dlg.exec():
                    return
                approved = dlg.approved()
            todo = [p for p in self._plan if p.action in ("new", "update") or p.name in approved]
            waiting = [p for p in self._plan if p.action == "too_big"]
            if not todo:
                QMessageBox.information(self, "Audiobookshelf", "Alle freigegebenen Hörbücher sind auf dem Server "
                                        "aktuell." if not waiting else
                                        f"{len(waiting)} Hörbuch/Hörbücher sind zu groß für den Weg über Cloudflare und "
                                        "warten, bis die Upload-Adresse erreichbar ist (siehe „Upload-User erzeugen …“).")
                return
            self._run(todo, approved)

        def failed(msg):
            self._set_busy(False)
            QMessageBox.warning(self, "Audiobookshelf", msg)

        run_in_background(work, planned, failed)

    @staticmethod
    def _ensure_replace_rights(c: AbsClient, s: Settings) -> None:
        """Vor dem Ersetzen: Upload-Benutzern von vor 0.4.0 die Rechte „Ändern“ und „Löschen“ geben.

        ABS verlangt sie seit v2.39. Klappt das nicht, läuft der Abgleich trotzdem weiter; das
        betroffene Hörbuch meldet dann den Grund (``AbsClient.upload``).
        """
        try:
            user = c.find_user(s.abs_upload_user)
            if user and user.get("type") == "user":  # nie ein Admin-Konto umstellen
                c.grant_upload(user, [s.abs_library_id])
        except AbsError as e:
            log.warning("Rechte des Upload-Benutzers nicht aktualisiert: %s", e)

    def _run(self, plan: list[abs_sync.PlanItem], approved: set[str]) -> None:
        s = self.settings
        route = self._route
        store = self.releases()
        self._cancel.clear()
        self._running = True
        self.cancel_btn.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self._show_state()
        result: dict = {}

        def work(report):
            uploader = route.upload_client(s) if route else None
            with AbsClient.connect(s.abs_url, get_abs_key(s), s.abs_cert_sha256) as c:
                if uploader is not None and any(p.action == "update" for p in plan):
                    self._ensure_replace_rights(c, s)
                try:
                    res = abs_sync.execute(c, s.abs_library_id, s.abs_folder_id, plan, store, approved, report,
                                           self._cancel, upload_client=uploader)
                finally:
                    if uploader is not None:
                        uploader.close()
                try:
                    result["items"] = c.library_items(s.abs_library_id)
                except AbsError as e:
                    log.warning("Bibliothek nach dem Übertragen nicht abfragbar: %s", e)
                return res

        def finish():
            self._running = False
            self.cancel_btn.setEnabled(False)
            self.progress.setVisible(False)
            if "items" in result:
                self._items = result["items"]
            self._show_state()
            self.refresh()

        def done(res):
            finish()
            msg = f"{len(res.done)} Hörbuch/Hörbücher zu Audiobookshelf übertragen."
            if self._cancel.is_set():
                msg += " Abgebrochen."
            self.status.emit(msg)
            if res.errors:
                QMessageBox.warning(self, "Audiobookshelf", msg + "\n\nFehler:\n" + "\n".join(res.errors[:10]))
            else:
                QMessageBox.information(self, "Audiobookshelf", msg)

        def failed(msg):
            finish()
            QMessageBox.warning(self, "Audiobookshelf", f"Übertragen fehlgeschlagen:\n{msg}")

        def progress(frac, name):
            self.progress.setValue(int(frac * 100))
            self.progress.setFormat(f"{name} – %p %")

        run_in_background(work, done, failed, progress)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != C_RELEASE:
            return
        name = self.table.item(item.row(), C_NAME).data(Qt.ItemDataRole.UserRole)
        self.releases().set_released([name], TARGET, item.checkState() == Qt.CheckState.Checked)
        self.refresh()
        self.releases_changed.emit()
