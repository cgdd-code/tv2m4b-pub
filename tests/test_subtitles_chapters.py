from tv2m4b.chapters import Silence, compute_chapters, grid_targets, snap
from tv2m4b.subtitles import Cue, parse_subtitles, parse_ttml_time, sentence_at, shorten, transcript

EBU = """<?xml version="1.0"?>
<tt:tt xmlns:tt="http://www.w3.org/ns/ttml" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" ttp:timeBase="media">
<tt:body><tt:div>
<tt:p begin="10:00:00.440" end="10:00:02.240"><tt:span>*Titelmusik*</tt:span></tt:p>
<tt:p begin="10:00:05.000" end="10:00:07.000"><tt:span>Guten Abend,</tt:span><tt:br/><tt:span>meine Damen.</tt:span></tt:p>
<tt:p begin="10:10:01.000" end="10:10:03.000"><tt:span>Das ist ein neuer Satz.</tt:span></tt:p>
</tt:div></tt:body></tt:tt>"""

ORF = """<?xml version="1.0" encoding="UTF-8"?><tt xmlns="http://www.w3.org/ns/ttml"><body><div>
<p begin="2.60s" end="5.60s">UT: Jemand</p><p begin="34.10s" end="38.00s">Hallo &lt;br/&gt;Welt.</p></div></body></tt>"""

VTT = """WEBVTT

1
00:00:00.000 --> 00:00:02.720 align:middle
<c.textBlue>Untertitel:</c>

2
00:01:03.480 --> 00:01:05.480 align:middle
<c.textYellow>Oah, ist es kalt</c>
<c.textWhite>da draußen.</c>
"""


def test_ebu_tt_offset_and_br():
    cues = parse_subtitles(EBU, media_duration=1800)
    assert cues[0].start == 0.44 or abs(cues[0].start - 0.44) < 1e-6
    assert cues[1].text == "Guten Abend, meine Damen."
    assert abs(cues[2].start - 601) < 1e-6


def test_orf_seconds_and_escaped_br():
    cues = parse_subtitles(ORF)
    assert cues[1].text == "Hallo Welt."
    assert not cues[0].is_speech


def test_vtt():
    cues = parse_subtitles(VTT)
    assert cues[1].text == "Oah, ist es kalt da draußen."
    assert abs(cues[1].start - 63.48) < 1e-6


def test_time_formats():
    assert parse_ttml_time("00:00:01:12", frame_rate=25) == 1 + 12 / 25
    assert parse_ttml_time("1500ms") == 1.5
    assert parse_ttml_time("20000000t") == 2.0


def test_sentence_and_shorten():
    cues = [Cue(10, 12, "Das ist der"), Cue(12, 14, "erste Satz. Und dann mehr."), Cue(15, 16, "Weiter.")]
    assert sentence_at(cues, 9) == "Das ist der erste Satz."
    assert shorten("Ein sehr langer Satz mit vielen Wörtern darin", 20).endswith("…")
    assert len(shorten("Ein sehr langer Satz mit vielen Wörtern darin", 20)) <= 20
    assert transcript([Cue(0, 1, "a"), Cue(1, 2, "a"), Cue(2, 3, "b")]) == "a\nb"


def test_grid_and_snap():
    assert grid_targets(3600, 10) == [600, 1200, 1800, 2400, 3000]
    assert grid_targets(620, 10) == []  # letztes Kapitel wäre zu kurz
    assert snap(600, [580.0, 640.0], []) == 580.0
    assert snap(600, [], [Silence(610, 612)]) == 611
    assert snap(600, [700.0], []) == 600


def test_compute_chapters_names():
    cues = [Cue(590, 592, "Vorher etwas."), Cue(598, 600, "Neues Kapitel beginnt hier.")]
    ch = compute_chapters(1500, 10, cues, [])
    assert ch[0][0] == 0
    assert abs(ch[1][0] - 597.7) < 1e-6
    assert ch[1][1] == "Neues Kapitel beginnt hier."
    assert ch[2][1].startswith("Kapitel 3")


def test_chapter_name_ignores_tail_of_previous_sentence():
    """Regression (ZDF): Untertitel, der kurz vor der Kapitelgrenze beginnt, gehört zum alten Satz."""
    cues = [
        Cue(174.04, 178.2, "Und wenn das jemand sagt, dann kann das natürlich ein politischer Gegner sehr gut"),
        Cue(178.24, 179.52, "auch instrumentalisieren."),
        Cue(179.56, 182.6, "Und dann kann man auf der Suche nach Antworten,"),
        Cue(182.64, 185.4, "unheimlich viele Perspektiven abklappern."),
    ]
    assert sentence_at(cues, 179.26).startswith("Und dann kann man")
    # Mitten im Satz: zum nächsten Satzanfang springen
    assert sentence_at(cues[:2] + [Cue(180, 181, "Neuer Satz.")], 178.0) == "Neuer Satz."
