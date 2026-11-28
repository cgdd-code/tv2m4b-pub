"""Alternative Namensauflösung (DNS) über Cloudflare oder Quad9.

Hintergrund
-----------
Ist der DNS-Server des eigenen Netzes gestört (Router, VPN, Werbeblocker,
virtuelle Maschine), scheitern Anfragen mit „[Errno 8] nodename nor servname
provided“. Dieses Modul kann Hostnamen stattdessen über **DNS-over-HTTPS**
(RFC 8484) direkt bei Cloudflare oder Quad9 auflösen.

* Die Anbieter werden über ihre **festen IP-Adressen** angesprochen – zur
  Auflösung wird also selbst kein DNS benötigt.
* Die Verbindung ist per TLS verschlüsselt; das Zertifikat wird geprüft.
* Es wird nur die Adresse ermittelt. Die eigentliche Verbindung (z. B. zu
  mediathekviewweb.de) prüft ihr TLS-Zertifikat weiterhin gegen den
  *Hostnamen* – eine falsche Adresse würde also auffallen.

Umsetzung
---------
``install(mode)`` ersetzt ``socket.getaddrinfo`` prozessweit durch eine Hülle.
Damit wirkt die Einstellung auf **alle** Python-Netzwerkzugriffe (Suche,
Downloads, Webseitenbilder, Untertitel, WebDAV). Nicht erfasst sind externe
Programme wie ffmpeg (nur für HLS-Streams relevant) – diese nutzen immer den
DNS des Systems.

Modi
----
``system``      nur der DNS des Systems (wie bisher)
``auto``        System zuerst; schlägt es fehl → Cloudflare → Quad9 (Vorgabe)
``cloudflare``  Cloudflare zuerst; bei Fehler Quad9, dann System
``quad9``       Quad9 zuerst; bei Fehler Cloudflare, dann System
"""

from __future__ import annotations

import base64
import ipaddress
import logging
import random
import socket
import struct
import threading
import time

log = logging.getLogger(__name__)

MODES: dict[str, str] = {
    "auto": "Automatisch – System, bei Störung Cloudflare/Quad9 (empfohlen)",
    "system": "Nur System-DNS (Einstellung des Mac)",
    "cloudflare": "Immer Cloudflare (1.1.1.1)",
    "quad9": "Immer Quad9 (9.9.9.9)",
}

#: DNS-over-HTTPS-Endpunkte je Anbieter (über IP-Adressen erreichbar, Zertifikat enthält die IP).
PROVIDERS: dict[str, list[str]] = {
    "cloudflare": ["https://1.1.1.1/dns-query", "https://1.0.0.1/dns-query"],
    "quad9": ["https://9.9.9.9/dns-query", "https://149.112.112.112/dns-query"],
}
PROVIDER_NAMES = {"cloudflare": "Cloudflare", "quad9": "Quad9"}

_TYPE_A, _TYPE_AAAA = 1, 28
_TIMEOUT = 5.0

_original_getaddrinfo = socket.getaddrinfo
_mode = "system"
_installed = False
_cache: dict[str, tuple[float, list[str]]] = {}
_lock = threading.Lock()
_local = threading.local()  # Schutz gegen Rekursion (DoH-Anfrage selbst)


# ---------------------------------------------------------------------------
# DNS-Nachrichten (RFC 1035) bauen und lesen
# ---------------------------------------------------------------------------


def build_query(host: str, qtype: int) -> bytes:
    """DNS-Anfrage im Binärformat (ID 0, wie von RFC 8484 für Caching empfohlen)."""
    header = struct.pack(">HHHHHH", 0, 0x0100, 1, 0, 0, 0)  # RD=1, eine Frage
    qname = b"".join(bytes([len(p)]) + p.encode("idna") for p in host.rstrip(".").split(".")) + b"\0"
    return header + qname + struct.pack(">HH", qtype, 1)


def _skip_name(data: bytes, pos: int) -> int:
    while True:
        length = data[pos]
        if length == 0:
            return pos + 1
        if length & 0xC0 == 0xC0:  # Kompressionszeiger
            return pos + 2
        pos += 1 + length


def parse_response(data: bytes) -> tuple[list[str], int]:
    """IP-Adressen (A/AAAA) und kleinste TTL aus einer DNS-Antwort lesen."""
    _id, flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
    rcode = flags & 0x000F
    if rcode != 0:
        raise OSError(f"DNS-Antwort mit Fehlercode {rcode}")
    pos = 12
    for _ in range(qd):
        pos = _skip_name(data, pos) + 4
    ips: list[str] = []
    ttl_min = 3600
    for _ in range(an):
        pos = _skip_name(data, pos)
        rtype, _cls, ttl, rdlen = struct.unpack(">HHIH", data[pos : pos + 10])
        pos += 10
        rdata = data[pos : pos + rdlen]
        pos += rdlen
        if rtype == _TYPE_A and rdlen == 4:
            ips.append(socket.inet_ntop(socket.AF_INET, rdata))
            ttl_min = min(ttl_min, ttl)
        elif rtype == _TYPE_AAAA and rdlen == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, rdata))
            ttl_min = min(ttl_min, ttl)
    return ips, ttl_min


# ---------------------------------------------------------------------------
# DNS-over-HTTPS
# ---------------------------------------------------------------------------


def resolve_doh(host: str, provider: str) -> list[str]:
    """``host`` über DNS-over-HTTPS beim Anbieter auflösen (IPv4 zuerst, dann IPv6)."""
    import httpx  # spät importieren (Modul soll auch ohne httpx ladbar bleiben)

    last: Exception | None = None
    for url in PROVIDERS[provider]:
        try:
            ips: list[str] = []
            ttl = 3600
            _local.active = True  # Verbindung zur IP-Adresse braucht keine Auflösung
            # HTTP/2: Quad9 lehnt DoH über HTTP/1.1 ab (505).
            with httpx.Client(timeout=_TIMEOUT, http2=True, headers={"accept": "application/dns-message"}) as c:
                for qtype in (_TYPE_A, _TYPE_AAAA):
                    q = base64.urlsafe_b64encode(build_query(host, qtype)).rstrip(b"=").decode()
                    r = c.get(url, params={"dns": q})
                    r.raise_for_status()
                    found, t = parse_response(r.content)
                    ips += found
                    ttl = min(ttl, t)
            if ips:
                with _lock:
                    _cache[host.lower()] = (time.monotonic() + max(30, min(ttl, 3600)), ips)
                return ips
            last = OSError(f"{host}: keine Adresse bei {PROVIDER_NAMES[provider]}")
        except Exception as e:  # nächsten Endpunkt probieren
            last = e
        finally:
            _local.active = False
    raise OSError(f"{PROVIDER_NAMES[provider]}: {last}")


def _cached(host: str) -> list[str] | None:
    with _lock:
        hit = _cache.get(host.lower())
    if hit and hit[0] > time.monotonic():
        return hit[1]
    return None


def _order(mode: str) -> list[str]:
    """Reihenfolge der Quellen je Modus („system“ = System-DNS)."""
    return {
        "system": ["system"],
        "auto": ["system", "cloudflare", "quad9"],
        "cloudflare": ["cloudflare", "quad9", "system"],
        "quad9": ["quad9", "cloudflare", "system"],
    }.get(mode, ["system"])


def _is_literal(host) -> bool:
    if host is None or isinstance(host, bytes):
        return True
    h = str(host).strip("[]")
    if h in ("localhost", "") or h.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(h.split("%")[0])
        return True
    except ValueError:
        return False


def _addrinfo(ips: list[str], port, family, type_, proto) -> list:
    if isinstance(port, str) and not port.isdigit():
        port = socket.getservbyname(port)
    port = int(port or 0)
    out = []
    for ip in ips:
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        if family not in (0, socket.AF_UNSPEC, fam):
            continue
        sockaddr = (ip, port, 0, 0) if fam == socket.AF_INET6 else (ip, port)
        out.append((fam, type_ or socket.SOCK_STREAM, proto or socket.IPPROTO_TCP, "", sockaddr))
    if not out:
        raise socket.gaierror(socket.EAI_NONAME, "keine passende Adresse")
    # IPv4 zuerst – in vielen Heimnetzen (und VMs) funktioniert IPv6 nicht zuverlässig.
    out.sort(key=lambda a: a[0] != socket.AF_INET)
    return out


def _ip_literal(host) -> str | None:
    """Reine IP-Adresse (ohne Klammern/Zone) oder ``None``."""
    if not isinstance(host, str):
        return None
    h = host.strip("[]").split("%")[0]
    try:
        return str(ipaddress.ip_address(h))
    except ValueError:
        return None


def _getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):  # noqa: A002 (Signatur wie socket)
    if _mode == "system":
        return _original_getaddrinfo(host, port, family, type, proto, flags)
    ip = _ip_literal(host)
    if ip is not None and family in (0, socket.AF_UNSPEC, socket.AF_INET6 if ":" in ip else socket.AF_INET):
        # IP-Adressen (z. B. 1.1.1.1 für DoH) selbst beantworten – so hängt die
        # Ausweich-Auflösung nicht vom gestörten System-Resolver ab.
        return _addrinfo([ip], port, family, type, proto)
    if getattr(_local, "active", False) or _is_literal(host):
        return _original_getaddrinfo(host, port, family, type, proto, flags)
    errors = []
    for source in _order(_mode):
        try:
            if source == "system":
                return _original_getaddrinfo(host, port, family, type, proto, flags)
            ips = _cached(host) or resolve_doh(host, source)
            log.debug("DNS %s → %s (über %s)", host, ips, PROVIDER_NAMES[source])
            return _addrinfo(ips, port, family, type, proto)
        except (OSError, socket.gaierror) as e:
            errors.append(f"{source}: {e}")
    log.warning("Namensauflösung für %s fehlgeschlagen: %s", host, " | ".join(errors))
    raise socket.gaierror(socket.EAI_NONAME, f"{host} nicht auflösbar ({'; '.join(errors)})")


def install(mode: str) -> None:
    """Modus setzen und (einmalig) die Auflösung umleiten."""
    global _mode, _installed
    _mode = mode if mode in MODES else "auto"
    if not _installed:
        socket.getaddrinfo = _getaddrinfo
        _installed = True
    with _lock:
        _cache.clear()
    log.info("DNS-Modus: %s", MODES[_mode])


def current_mode() -> str:
    return _mode


def test_provider(provider: str, host: str = "mediathekviewweb.de") -> str:
    """Kurzer Test für die Einstellungen: Auflösung über einen Anbieter."""
    if provider == "system":
        t = time.monotonic()
        infos = _original_getaddrinfo(host, 443)
        return f"System-DNS: {host} → {infos[0][4][0]} ({(time.monotonic() - t) * 1000:.0f} ms)"
    t = time.monotonic()
    ips = resolve_doh(host, provider)
    return f"{PROVIDER_NAMES[provider]}: {host} → {', '.join(ips[:2])} ({(time.monotonic() - t) * 1000:.0f} ms)"


__all__ = ["MODES", "install", "current_mode", "resolve_doh", "test_provider", "random"]
