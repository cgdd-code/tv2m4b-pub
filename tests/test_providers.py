"""Direkte Suche bei den Sendern (``tv2m4b/providers``): aufgezeichnete Antworten, keine Netzzugriffe.

``fixtures/sender.zip`` enthält bereinigte Aufzeichnungen aus oerr-dl (je Sender ``index.json``:
Adresse → Datei oder ``{"status": …}``).
"""

import json
import os
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tv2m4b import downloader  # noqa: E402
from tv2m4b.models import Episode  # noqa: E402
from tv2m4b.mvw_api import SearchParams, SearchResult, dedupe  # noqa: E402
from tv2m4b.providers import DirectClient, ProviderError, SeriesLink, web_key  # noqa: E402
from tv2m4b.providers import arte, base, convert  # noqa: E402
from tv2m4b.providers.http import Http  # noqa: E402

ZIP = Path(__file__).parent / "fixtures" / "sender.zip"


def _key(url: str):
    """Adresse ohne GraphQL-Abfragetext (Leerzeichen, Reihenfolge) vergleichbar machen."""
    u = urlsplit(url)
    q = dict(parse_qsl(u.query, keep_blank_values=True))
    if "variables" in q:
        q.pop("query", None)
        q["variables"] = json.dumps({k: v for k, v in json.loads(q["variables"]).items() if v is not None},
                                    sort_keys=True)
    return u.hostname, u.path, tuple(sorted(q.items()))


@pytest.fixture(scope="module")
def recorded():
    out = {}
    with zipfile.ZipFile(ZIP) as z:
        for p in ("ard", "zdf", "arte", "dreisat"):
            for url, name in json.loads(z.read(f"{p}/index.json")).items():
                out[_key(url)] = (200, z.read(f"{p}/{name}")) if isinstance(name, str) else (name["status"], b"")
    return out


def client(recorded, override=None):
    """Client mit aufgezeichneten Antworten; ``override(request)`` darf vorher antworten."""
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if override and (r := override(req)) is not None:
            return r
        status, body = recorded.get(_key(str(req.url)), (404, b""))
        return httpx.Response(status, content=body)

    c = DirectClient(Http(httpx.MockTransport(handler), sleep=lambda s: None))
    c.seen = seen
    return c


# -- Sender ---------------------------------------------------------------------

def test_ard_search_and_season(recorded):
    c = client(recorded)
    r = c.search(SearchParams(text="babylon berlin", channels=["ARD"]))
    link = next(s for s in r.series if s.title == "Babylon Berlin")
    assert link.provider == "ARD" and link.seasons == [1, 2, 3, 4, 5]
    season = c.load_season(link, 5)
    best, _ = dedupe(season.episodes)
    assert len(best) == 9 and all("(S05/E" in e.title and e.url_video_low.endswith(".mp4") for e in best)
    assert not any("Folge" in e.title and "|" in e.title for e in best)


def test_zdf_search_season_and_url(recorded):
    c = client(recorded)
    r = c.search(SearchParams(text="traumschiff", channels=["ZDF"]))
    link = next(s for s in r.series if s.title == "Das Traumschiff")
    assert link.seasons[-1] == 39 and link.seasons == sorted(link.seasons)
    season = c.load_season(link, 39)
    assert len({e.id.removesuffix("#ad") for e in season.episodes}) == 3
    one = c.open_url("https://www.zdf.de/video/serien/das-traumschiff-104/bangkok-112").episodes
    assert one[0].id == "zdf:bangkok-112" and "(S39/E01)" in one[0].title
    # Serie ohne Staffelangabe: erst wählen lassen, nichts laden
    overview = c.open_url("https://www.zdf.de/serien/das-traumschiff-104")
    assert overview.episodes == [] and overview.series[0].seasons == link.seasons
    with pytest.raises(ProviderError, match="Staffel 8"):  # Lücke in der Mediathek
        c.load_season(link, 8)


def test_dreisat_search_and_series(recorded):
    c = client(recorded)
    r = c.search(SearchParams(text="streets of berlin", channels=["3Sat"]))
    assert len(r.episodes) >= 4 and {e.channel for e in r.episodes} == {"3Sat"}
    assert c.load_season(SeriesLink("3sat", "x", "https://www.3sat.de/gesellschaft/streets-of-berlin"), None).episodes


def test_arte_search_and_collection(recorded):
    c = client(recorded)
    assert c.search(SearchParams(text="Tschernobyl", channels=["ARTE.DE"])).episodes
    page = next(k for k in recorded if k[0] == "www.arte.tv")
    r = c.open_url(f"https://www.arte.tv{page[1]}")
    assert r.series[0].title == "Die Welt von morgen"
    assert len({e.id.partition("#")[0] for e in r.episodes}) == 6


def test_zdf_token_is_renewed_once(recorded):
    rejected = []

    def once(req):
        if req.url.path == "/graphql" and not rejected:
            rejected.append(1)
            return httpx.Response(403)

    c = client(recorded, once)
    assert c.search(SearchParams(text="traumschiff", channels=["ZDF"])).episodes
    assert sum(r.url.path == "/suche" for r in c.seen) == 2


def test_one_provider_down_others_still_answer(recorded):
    c = client(recorded, lambda r: httpx.Response(500) if r.url.host.endswith("ardmediathek.de") else None)
    r = c.search(SearchParams(text="traumschiff", channels=["ARD", "ZDF"]))
    assert r.episodes and any(n.startswith("ARD:") for n in r.notes)
    with pytest.raises(ProviderError):
        c.search(SearchParams(text="traumschiff", channels=["ARD"]))


def test_unusual_answers_do_not_crash(recorded):
    c = client(recorded, lambda r: httpx.Response(200, text='{"teasers": 5}'))
    with pytest.raises(ProviderError, match="ARD: unerwartete Antwort"):
        c.search(SearchParams(text="x", channels=["ARD"]))
    with pytest.raises(ProviderError, match="nur bei MediathekViewWeb"):
        c.search(SearchParams(text="x", channels=["ORF"]))
    with pytest.raises(ProviderError, match="nicht unterstützt"):
        c.open_url("https://example.org/video/1")


def test_http_429_gives_up_politely_and_answers_are_remembered():
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(429, headers={"retry-after": "600"}) if req.url.path == "/zu" else httpx.Response(200, text="ok")

    h = Http(httpx.MockTransport(handler), sleep=lambda s: None)
    with pytest.raises(base.Busy):
        h.get("https://a.example/zu")
    assert len(calls) == 1  # nicht weiter nachbohren
    assert h.get("https://b.example/x") == h.get("https://b.example/x") == "ok" and len(calls) == 2


# -- Umwandlung --------------------------------------------------------------------

def _item(**kw):
    v = base.Variant
    d = dict(id="zdf:a", channel="ZDF", topic="Serie", title="Titel", season=18, episode=8, variants=[
        v("normal", "deu", 1080, "n1080.mp4"), v("normal", "deu", 270, "n270.mp4"), v("normal", "deu", 0, "n.m3u8", True),
        v("ad", "deu", 360, "ad360.mp4"), v("andere", "deu", 270, "dgs.mp4")])
    return base.Item(**{**d, **kw})


def test_audio_description_becomes_second_episode():
    n, ad = convert.to_episodes(_item())
    assert (n.id, n.title, n.url_video_low, n.url_video) == ("zdf:a", "Titel (S18/E08)", "n270.mp4", "n1080.mp4")
    assert (ad.id, ad.url_video_low) == ("zdf:a#ad", "ad360.mp4") and ad.is_audio_description
    assert dedupe([n, ad])[0] == [ad]
    foreign, = convert.to_episodes(_item(variants=[base.Variant("original", "eng", 270, "o.mp4")]))
    assert foreign.title.endswith("(Originalversion)")


def test_numbers_are_not_added_twice():
    assert convert.numbered_title(_item(title="X (S18/E08)")) == "X (S18/E08)"
    assert convert.numbered_title(_item(season=0)) == "Titel (Folge 8)"
    assert convert.numbered_title(_item(season=0, title="Titel (8/9)")) == "Titel (8/9)"


def test_age_restriction_hours():
    at = lambda h: datetime(2026, 1, 1, h)  # noqa: E731
    assert base.age_open(12, at(12)) and not base.age_open(16, at(12)) and base.age_open(16, at(22))
    assert not base.age_open(18, at(22)) and base.age_open(18, at(5))


def test_web_key_is_the_same_for_both_searches():
    assert web_key("https://www.zdf.de/video/serien/x-100/bangkok-112") == web_key("https://www.zdf.de/a/bangkok-112.html")
    assert web_key("https://www.arte.tv/de/videos/133252-014-A/x/") == "web:arte:133252-014-A"
    assert web_key("https://www.arte.tv/de/") == web_key("https://example.org/a") == web_key("") == ""


# -- ARTE: HLS mit getrennten Spuren ------------------------------------------------

MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Français",LANGUAGE="fr",DEFAULT=YES,URI="fr.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="AD",LANGUAGE="de",CHARACTERISTICS="public.accessibility.describes-video",URI="ad.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Klar",LANGUAGE="de",CHARACTERISTICS="public.accessibility.enhances-speech-intelligibility",URI="klar.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Deutsch",LANGUAGE="de",URI="de.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",LANGUAGE="fr",URI="ut-fr.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",LANGUAGE="de",CHARACTERISTICS="public.accessibility.transcribes-spoken-dialog",URI="ut-de.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=900,AUDIO="a"
gross.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=100,AUDIO="a"
klein.m3u8
"""


@pytest.fixture
def hls(monkeypatch):
    files = {"m.m3u8": MASTER, "ut-de.m3u8": "#EXTM3U\n#EXTINF:9,\nut.vtt\n", "ut.vtt": "WEBVTT\n",
             "ohne.m3u8": "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nk.m3u8\n"}

    def handler(req):
        body = files.get(req.url.path.lstrip("/"))
        return httpx.Response(200, text=body) if body else httpx.Response(404)

    monkeypatch.setattr(downloader, "_client", lambda t=0: httpx.Client(transport=httpx.MockTransport(handler)))
    return "https://h.example/"


def test_hls_audio_track_selection(hls):
    assert downloader.hls_streams(hls + "m.m3u8") == (hls + "klein.m3u8", hls + "de.m3u8")
    assert downloader.hls_streams(hls + "m.m3u8#ad") == (hls + "klein.m3u8", hls + "ad.m3u8")
    assert downloader.hls_streams(hls + "ohne.m3u8") == (hls + "k.m3u8", "")
    with pytest.raises(downloader.DownloadError):  # nie still die falsche Fassung laden
        downloader.hls_streams(hls + "ohne.m3u8#ad")
    assert downloader.download_subtitle(hls + "m.m3u8#ut").startswith(b"WEBVTT")


def test_arte_versions():
    def build(*codes):
        return arte.build_item("1", {"metadata": {"title": "T"}, "streams": [
            {"url": "m.m3u8", "versions": [{"eStat": {"ml5": c}} for c in codes]}]}, {})

    assert [(v.kind, v.url) for v in build("VA-STA", "VAAUD", "VA-STMA").variants] == [
        ("normal", "m.m3u8"), ("ad", "m.m3u8#ad")]
    assert build("VA-STMA").subtitle == "m.m3u8#ut"
    assert build("VOF-STA").variants[0].kind == "original"
    assert arte.build_item("1", {"metadata": {"title": "T"}, "streams": []}, {}) is None  # noch nicht gesendet


# -- Suchreiter ---------------------------------------------------------------------

@pytest.fixture
def tab():
    from PySide6.QtWidgets import QApplication

    from tv2m4b.config import Settings
    from tv2m4b.gui.search_tab import SearchTab

    app = QApplication.instance() or QApplication([])
    t = SearchTab(Settings(), lambda: {"zdf:alt"})
    t.app = app
    return t


def _ep(i, title, topic="Serie"):
    return Episode(id=i, channel="ZDF", topic=topic, title=title, duration=600, timestamp=1)


def test_season_is_loaded_checked_and_added_as_one_book(tab, monkeypatch):
    from tv2m4b.gui import search_tab

    monkeypatch.setattr(search_tab, "run_in_background", lambda f, ok, err: ok(f(None)))
    link = SeriesLink("ZDF", "Serie", "https://www.zdf.de/serien/serie-1", [1, 2])
    asked = []

    class Fake:
        def search(self, p):
            return SearchResult([], 0, 0, 0, series=[link], more=False)

        def load_season(self, s, n):
            asked.append((s, n))
            return SearchResult([_ep("zdf:b", "B (S02/E02)"), _ep("zdf:a", "A (S02/E01)"),
                                 _ep("zdf:a#ad", "A (S02/E01) (Audiodeskription)"), _ep("zdf:alt", "C (S02/E03)")], 4, 0, 4)

    tab.client = Fake()
    assert not tab.series_bar.isVisibleTo(tab)
    tab.query.setText("serie")
    tab.search()
    assert tab.series_bar.isVisibleTo(tab) and "Staffel wählen" in tab.notes.text()
    assert tab.season_box.currentText() == "Staffel 2"  # neueste zuerst
    tab.season_btn.click()
    assert asked == [(link, 2)] and set(tab.model.checked) == {"zdf:a#ad", "zdf:b"}  # Archiviertes nicht
    added = []
    tab.add_requested.connect(lambda *a: added.append(a))
    tab._ask_mixed = lambda eps: "mixed"  # nur A gibt es als Hörfassung (siehe test_versions.py)
    tab.book_btn.click()
    (eps, as_group, title), = added
    assert as_group and title == "Serie – Staffel 2" and [e.id for e in eps] == ["zdf:a#ad", "zdf:b"]


def test_source_switch(tab):
    from dataclasses import replace

    from tv2m4b.mvw_api import MediathekClient

    assert isinstance(tab.client, DirectClient) and not tab.channels._channel_boxes["ORF"].isEnabled()
    tab.update_settings(replace(tab.settings, search_source="mvw"))
    assert isinstance(tab.client, MediathekClient) and tab.channels._channel_boxes["ORF"].isEnabled()
