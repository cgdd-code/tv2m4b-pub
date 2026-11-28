from datetime import date
from pathlib import Path

from PIL import Image

from tv2m4b import imaging
from tv2m4b.config import Settings, load_settings, save_settings
from tv2m4b.models import Episode, EpisodeState, GroupState, group_from_dict, group_to_dict
from tv2m4b.mvw_api import ALL_CHANNELS, SearchParams, build_query, dedupe
from tv2m4b.naming import build_stem, output_path
from tv2m4b.pipeline import QueueStore
from tv2m4b.webimages import extract_candidates


def ep(id, title, topic="Tatort", duration=5400, **kw):
    return Episode(id=id, channel=kw.pop("channel", "ARD"), topic=topic, title=title, duration=duration, **kw)


def test_naming(tmp_path: Path):
    assert build_stem("Tatort", "Tatort: Die Welle / Teil 1?") == "Tatort_Die-Welle-Teil-1"
    p1 = output_path(tmp_path, "Tatort", "X", date(2026, 11, 14))
    assert p1.name == "Tatort_X_2026-11-14_tv2m4b.m4b"
    p1.write_text("")
    assert output_path(tmp_path, "Tatort", "X", date(2026, 11, 14)).name == "Tatort_X_2026-11-14_tv2m4b_V1.m4b"
    assert len(build_stem("T" * 300, "x")) <= 120


def test_query_channels_or():
    q = build_query(SearchParams("tatort", channels=["ARD", "BR"], duration_min=80))
    assert {"fields": ["channel"], "query": "ARD"} in q["queries"]
    assert q["duration_min"] == 4800
    q = build_query(SearchParams("tatort", channels=list(ALL_CHANNELS)))
    assert len(q["queries"]) == 1  # alle Sender = kein Senderfilter


def test_audio_description_and_dedupe():
    a = ep("1", "Die Welle")
    b = ep("2", "Die Welle (Hörfassung)")
    c = ep("3", "Die Welle (Audiodeskription)", url_subtitle="x")
    assert b.is_audio_description and c.is_audio_description and not a.is_audio_description
    kept, groups = dedupe([a, b, c])
    assert [e.id for e in kept] == ["3"]
    assert ep("4", "Tatort: Die Welle").clean_title == "Die Welle"


def test_settings_roundtrip(tmp_path: Path):
    s = Settings(base=tmp_path)
    s.chapter_minutes = 7
    s.mono = True
    s.channels = "ARD,ORF"
    save_settings(s)
    t = load_settings(tmp_path)
    assert (t.chapter_minutes, t.mono, t.channel_list()) == (7, True, ["ARD", "ORF"])
    assert t.archive_path == tmp_path / "archiv"
    assert t.webdav_url == "https://app.koofr.net/dav/Koofr" and t.webdav_target == "tv2m4b"


def test_queue_store_persist_and_resume(tmp_path: Path):
    st = QueueStore(tmp_path)
    g = st.add_group("Serie", [ep("1", "Folge 1"), ep("2", "Folge 2")])
    assert st.add_group("Doppelt", [ep("1", "Folge 1")]) is None
    g.jobs[0].state = EpisodeState.DOWNLOADING
    g.jobs[1].state = EpisodeState.PROCESSING
    g.state = GroupState.ENCODING
    st.save()
    st2 = QueueStore(tmp_path)  # „Neustart“
    g2 = st2.groups[0]
    assert g2.state == GroupState.WAITING
    assert [j.state for j in g2.jobs] == [EpisodeState.PENDING, EpisodeState.DOWNLOADED]
    d = group_to_dict(g2)
    assert group_from_dict(d).jobs[1].episode.title == "Folge 2"
    st2.split_group(g2.id)
    assert len(st2.groups) == 2
    merged = st2.merge_groups([g.id for g in st2.groups])
    assert merged is not None and len(merged.jobs) == 2


def test_square_cover_no_distortion():
    img = Image.new("RGB", (640, 360), (250, 250, 250))
    sq = imaging.square(img)
    assert sq.size == (1000, 1000)
    # Mitte = Originalbild (hell), Ränder oben/unten = Hintergrund
    assert sq.getpixel((500, 500))[0] > 240
    cover = imaging.make_cover(img, ["Ein ziemlich langer Titel einer Sendung"], "Thema")
    assert cover.size == (1000, 1000)
    dark = imaging.make_cover(Image.new("RGB", (640, 360), (5, 5, 5)), ["Titel"], "Thema")
    # Auf dunklem Grund weiße Schrift: es gibt sehr helle Pixel im Titelbereich
    assert dark.crop((50, 50, 950, 400)).convert("L").getextrema()[1] > 200


def test_web_image_extraction():
    html = """<meta property="og:image" content="https://www.ardmediathek.de/img?imwidth=1280&url=https%3A%2F%2Fapi.ardmediathek.de%2Fimage-service%2Fimages%2Furn%3Aard%3Aimage%3Aabc%3Fw%3D%7Bwidth%7D%26ch%3D1"/>
    <img src="https://www.zdf.de/assets/bild-100~384x216?cb=1"><img src="https://www.zdf.de/assets/bild-100~1920x1080?cb=1">
    <img src="/static/logo.png">"""
    c = extract_candidates(html, "https://example.org/")
    assert c[0].startswith("https://api.ardmediathek.de/image-service/images/urn:ard:image:abc")
    assert "w=1920" in c[0]
    assert any("~1920x1080" in u for u in c) and not any("~384x216" in u for u in c)
    assert not any("logo" in u for u in c)


def test_network_error_message():
    import httpx

    from tv2m4b.mvw_api import explain_network_error

    msg = explain_network_error(httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known"), "x.de")
    assert "DNS" in msg and "erneut versuchen" in msg
    assert "antwortet nicht" in explain_network_error(httpx.ReadTimeout("timed out"), "x.de")


def test_dns_message_roundtrip_and_settings(tmp_path):
    import struct

    from tv2m4b import dns
    from tv2m4b.config import Settings, load_settings, save_settings

    q = dns.build_query("mediathekviewweb.de", 1)
    assert q[12:] .startswith(b"\x10mediathekviewweb\x02de\x00")
    # Antwort mit einem A-Eintrag (Name als Kompressionszeiger auf die Frage)
    resp = struct.pack(">HHHHHH", 0, 0x8180, 1, 1, 0, 0) + q[12:] \
        + struct.pack(">HHHIH", 0xC00C, 1, 1, 120, 4) + bytes([152, 53, 185, 25])
    assert dns.parse_response(resp) == (["152.53.185.25"], 120)
    s = Settings(base=tmp_path)
    assert s.dns_mode == "auto"
    s.dns_mode = "quad9"
    save_settings(s)
    assert load_settings(tmp_path).dns_mode == "quad9"


def test_dns_fallback_when_system_resolver_fails(monkeypatch):
    """Simulierter Ausfall des System-DNS: im Modus „auto“ greift die Ausweich-Auflösung."""
    import socket

    from tv2m4b import dns

    def broken(*a, **k):
        raise socket.gaierror(8, "nodename nor servname provided, or not known")

    monkeypatch.setattr(dns, "_original_getaddrinfo", broken)
    monkeypatch.setattr(dns, "resolve_doh", lambda host, provider: ["152.53.185.25"])
    try:
        dns.install("auto")
        info = socket.getaddrinfo("mediathekviewweb.de", 443)
        assert info[0][4] == ("152.53.185.25", 443)
        assert socket.getaddrinfo("1.1.1.1", "443")[0][4] == ("1.1.1.1", 443)  # IPs ohne Resolver
        dns.install("system")
        import pytest

        with pytest.raises(socket.gaierror):
            socket.getaddrinfo("mediathekviewweb.de", 443)
    finally:
        dns.install("system")
