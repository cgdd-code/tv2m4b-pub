# SPDX-License-Identifier: GPL-3.0-or-later
"""HTTP-Zugang der Sender-Module: merkt sich Antworten und schont die Server (nach ``polite.rs``).

* Antworten gelten eine Stunde (höchstens 100 MB im Speicher, die ältesten weichen zuerst).
* ``api.zdf.de`` sperrt nach gut 300 Anfragen in 10 s für mehrere Minuten, 5 je Sekunde duldet es
  dauerhaft (gemessen für oerr-dl). Daher: 100 Anfragen sofort, danach 5 je Sekunde.
* Bei HTTP 429 wird kurz gewartet; dauert es länger, meldet ``Busy`` das verständlich.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit

import httpx

from .. import __version__
from .base import Busy, NotFound, ProviderError

log = logging.getLogger(__name__)

USER_AGENT = f"tv2m4b/{__version__} (Desktop-App)"

MAX_AGE = 3600.0
MAX_CHARS = 100_000_000
PATIENCE = 20.0  # so lange wartet eine Anfrage höchstens auf einen Sender, der ablehnt
PACED = {"api.zdf.de": (100.0, 5.0)}  # Server: (sofort frei, danach je Sekunde)


class Unauthorized(ProviderError):
    """HTTP 401/403 – Zugangstoken abgelaufen oder Inhalt gesperrt."""


class Http:
    """Von allen Sendern gemeinsam (und aus mehreren Threads) benutzter Client."""

    def __init__(self, transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self._client = httpx.Client(timeout=15.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                                    transport=transport)
        self._sleep = sleep
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._chars = 0
        self._budget: dict[str, tuple[float, float]] = {}  # Server → (freie Anfragen, Stand)
        self._refused: dict[str, float] = {}  # Server → frühestens wieder fragen

    def close(self) -> None:
        self._client.close()

    # -- Zwischenspeicher -----------------------------------------------------
    def _remembered(self, url: str) -> str | None:
        with self._lock:
            hit = self._cache.get(url)
            return hit[1] if hit and time.monotonic() - hit[0] < MAX_AGE else None

    def _remember(self, url: str, body: str) -> None:
        with self._lock:
            old = self._cache.pop(url, None)
            self._chars += len(body) - (len(old[1]) if old else 0)
            self._cache[url] = (time.monotonic(), body)
            while self._chars > MAX_CHARS and len(self._cache) > 1:
                _, (_, gone) = self._cache.popitem(last=False)
                self._chars -= len(gone)

    # -- Rücksicht --------------------------------------------------------------
    def _turn(self, host: str) -> float:
        """Nächsten Platz reservieren; Rückgabe: Wartezeit in Sekunden."""
        if host not in PACED:
            return 0.0
        burst, rate = PACED[host]
        now = time.monotonic()
        with self._lock:
            free, at = self._budget.get(host, (burst, now))
            free = min(burst, free + (now - at) * rate) - 1
            self._budget[host] = (free, now)
        return max(0.0, -free / rate)

    def get(self, url: str, headers: dict | None = None, fresh: bool = False) -> str:
        """Seite laden. ``fresh`` umgeht den Zwischenspeicher (z. B. für ein neues Token)."""
        if not fresh and (body := self._remembered(url)) is not None:
            return body
        host = urlsplit(url).hostname or ""
        waited, pause = 0.0, 4.0
        while True:
            blocked = self._refused.get(host, 0.0) - time.monotonic()
            if blocked > PATIENCE - waited:
                raise Busy(f"{host} nimmt gerade keine Anfragen an – bitte in einigen Minuten erneut versuchen.")
            if blocked > 0:
                self._sleep(blocked)
                waited += blocked
            if (turn := self._turn(host)) > 0:
                self._sleep(turn)
            try:
                r = self._client.get(url, headers=headers)
            except httpx.HTTPError as e:
                from ..mvw_api import explain_network_error

                raise ProviderError(explain_network_error(e, host)) from e
            if r.status_code == 429:
                try:
                    pause = max(1.0, float(r.headers.get("retry-after", "")))
                except ValueError:
                    pause *= 2
                log.warning("%s lehnt Anfragen ab (429), Pause %.0f s", host, pause)
                self._refused[host] = time.monotonic() + pause
                waited += 0.1  # auch ohne echte Wartezeit (Tests) irgendwann aufgeben
                continue
            if r.status_code in (401, 403):
                raise Unauthorized(f"{host} verweigert den Zugriff (HTTP {r.status_code}).")
            if r.status_code in (404, 410):
                raise NotFound("Diese Sendung oder Seite gibt es nicht (mehr).")
            if r.status_code >= 400:
                raise ProviderError(f"{host} antwortet mit HTTP {r.status_code}.")
            self._remember(url, r.text)
            return r.text

    def json(self, url: str, headers: dict | None = None):
        return parse_json(self.get(url, headers), url)


def parse_json(body: str, url: str):
    try:
        return json.loads(body)
    except ValueError as e:
        raise ProviderError(f"Unerwartete Antwort von {urlsplit(url).hostname}.") from e
