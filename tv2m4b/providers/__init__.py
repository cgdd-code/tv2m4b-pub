# SPDX-License-Identifier: GPL-3.0-or-later
"""Direkte Suche bei den Sendern: ARD, ZDF, 3sat und ARTE (seit 0.5.0).

**Lizenz:** Anders als das übrige tv2m4b (MIT) steht dieser Ordner unter der GPL-3.0 (Datei
``LICENSE`` hier im Ordner). Die Module sind eine Python-Fassung der Anbieter aus oerr-dl
(https://github.com/cgdd-code/oerr-dl, GPL-3.0); deren Logik für ARD, ZDF und ARTE geht auf die
Onlinesuche von MediathekView 15.0.0 zurück
(https://github.com/mediathekview/MediathekView, GPL-3.0,
``src/main/kotlin/mediathek/gui/tabs/tab_online_search/``).

Aufbau
------
* ``base``: Datentypen (``Item``, ``SeriesLink`` …), Fehler und kleine Helfer.
* ``http``: gemeinsamer HTTP-Zugang mit Zwischenspeicher und Rücksicht auf Anfragegrenzen.
* ``ard``, ``zdf``, ``dreisat``, ``arte``: je Sender Suche, Staffelliste, Staffel, Einzeladresse.
* ``convert``: macht aus einem ``Item`` die ``Episode``-Einträge des Programms.
* ``client``: ``DirectClient`` – gleiche Aufrufe wie ``mvw_api.MediathekClient``.

Die Schnittstellen sind **nicht offiziell** und können sich jederzeit ändern.
``scripts/check_providers.py`` prüft sie von Hand gegen die echten Server.
"""

from .base import ProviderError, SeriesLink
from .client import DirectClient, web_key

__all__ = ["DirectClient", "ProviderError", "SeriesLink", "web_key"]
