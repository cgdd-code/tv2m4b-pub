"""Dokumentation (docs/*.md) als PDF erzeugen – ohne zusätzliche Abhängigkeiten.

Aufruf (aus dem Projektordner, wird von scripts/build_app.sh aufgerufen)::

    .venv/bin/python scripts/build_docs.py build/docs

Ergebnis: ``Benutzerhandbuch.pdf`` und ``Technik.pdf`` im Zielordner.

Ablauf:

1. **Markdown → HTML** mit dem kleinen Konverter ``markdown_to_html`` in dieser
   Datei. Er kennt genau die Elemente, die unsere Doku benutzt: Überschriften
   (mit GitHub-kompatiblen Sprungmarken, damit Links wie
   ``#8-probleme-lösen`` auch im PDF funktionieren), Absätze, verschachtelte
   Listen (2 oder 4 Leerzeichen Einzug wie bei GitHub), Tabellen, Code-Blöcke,
   Zitate, Trennlinien sowie fett, kursiv, ``Code`` und Links im Text.
   Eine fremde Bibliothek (python-markdown o. Ä.) ist dafür nicht nötig.
2. **Titelseite und Inhaltsverzeichnis** (Kapitel und Unterkapitel, verlinkt)
   werden ergänzt; Version und Datum kommen aus ``tv2m4b.__version__``.
3. **HTML → PDF** mit Qt WebEngine (Chromium, Teil von PySide6-Addons), A4,
   Seitenzahlen im Fuß. WebEngine wird nur hier beim Bauen benutzt; die App
   selbst schließt es aus (siehe packaging/tv2m4b.spec) und wird nicht größer.
"""

from __future__ import annotations

import html
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: Quelle → (PDF-Dateiname, Untertitel auf der Titelseite)
DOCS = {
    "BENUTZERHANDBUCH.md": ("Benutzerhandbuch.pdf", "Benutzerhandbuch"),
    "TECHNIK.md": ("Technik.pdf", "Technische Dokumentation"),
}


# ---------------------------------------------------------------------------
# Markdown → HTML
# ---------------------------------------------------------------------------

def slugify(text: str) -> str:
    """Sprungmarke wie bei GitHub: klein, Satzzeichen weg, Leerzeichen → „-“, Umlaute bleiben.

    „8. Probleme lösen“ → „8-probleme-lösen“; „6. Archiv, Metadaten und WebDAV“ →
    „6-archiv-metadaten-und-webdav“.
    """
    text = re.sub(r"<[^>]+>", "", text)  # Formatierung (fett, Code) entfernen
    text = html.unescape(text).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def inline(text: str) -> str:
    """Formatierung innerhalb einer Zeile: Code, Links, fett, kursiv (HTML wird vorher maskiert)."""
    codes: list[str] = []

    def keep_code(m: re.Match) -> str:  # Code-Spannen vor allen anderen Regeln schützen
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


_LIST_RE = re.compile(r"^(\s*)([*-]|\d+\.)\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _split_row(line: str) -> list[str]:
    """Tabellenzeile in Zellen zerlegen; ``|`` innerhalb von `Code` trennt nicht."""
    cells, cur, in_code = [], "", False
    for ch in line.strip().strip("|"):
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def _render_list(lines: list[str]) -> str:
    """Verschachtelte Liste aus Zeilen mit Einzug bauen (Einzug ≥ 2 mehr = Unterliste)."""
    out: list[str] = []
    stack: list[tuple[int, str]] = []  # (Einzug, "ul"/"ol")
    for line in lines:
        m = _LIST_RE.match(line)
        if not m:  # Fortsetzungszeile des letzten Punkts
            out[-1] = out[-1] + " " + inline(line.strip())
            continue
        indent, marker, text = len(m.group(1).expandtabs(4)), m.group(2), m.group(3)
        kind = "ol" if marker[0].isdigit() else "ul"
        while stack and indent < stack[-1][0]:
            out.append(f"</li></{stack.pop()[1]}>")
        if not stack or indent > stack[-1][0] + 1:
            start = f' start="{marker[:-1]}"' if kind == "ol" and marker != "1." and not stack else ""
            out.append(f"<{kind}{start}>")
            stack.append((indent, kind))
        else:
            out.append("</li>")
        out.append("<li>" + inline(text))
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return "".join(out)


def markdown_to_html(md: str) -> tuple[str, list[tuple[int, str, str]]]:
    """Markdown in HTML umwandeln. Rückgabe: (HTML, Überschriften als (Ebene, Text, Sprungmarke))."""
    lines = md.splitlines()
    out: list[str] = []
    headings: list[tuple[int, str, str]] = []
    used: dict[str, int] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        # Code-Block
        if stripped.startswith("```"):
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(body)) + "</code></pre>")
            i += 1
            continue
        # Überschrift
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", stripped)
        if m:
            level, content = len(m.group(1)), inline(m.group(2))
            slug = slugify(content)
            if slug in used:  # doppelte Überschrift → „-1“, „-2“ … wie bei GitHub
                used[slug] += 1
                slug = f"{slug}-{used[slug]}"
            else:
                used[slug] = 0
            headings.append((level, content, slug))
            out.append(f'<h{level} id="{html.escape(slug)}">{content}</h{level}>')
            i += 1
            continue
        # Trennlinie
        if re.fullmatch(r"(-{3,}|\*{3,})", stripped):
            out.append("<hr>")
            i += 1
            continue
        # Tabelle (Kopfzeile + Trennzeile)
        if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            head = _split_row(stripped)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            t = ["<table><thead><tr>"] + [f"<th>{inline(c)}</th>" for c in head] + ["</tr></thead><tbody>"]
            for r in rows:
                r = (r + [""] * len(head))[:len(head)]
                t += ["<tr>"] + [f"<td>{inline(c)}</td>" for c in r] + ["</tr>"]
            out.append("".join(t) + "</tbody></table>")
            continue
        # Zitat
        if stripped.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>" + markdown_to_html("\n".join(quote))[0] + "</blockquote>")
            continue
        # Liste (bis zur nächsten Leerzeile, die nicht von einem eingerückten Punkt gefolgt wird)
        if _LIST_RE.match(line):
            block = []
            while i < len(lines):
                cur = lines[i]
                if not cur.strip():
                    nxt = lines[i + 1] if i + 1 < len(lines) else ""
                    if _LIST_RE.match(nxt) or (nxt.startswith("  ") and nxt.strip()):
                        i += 1
                        continue
                    break
                if block and not _LIST_RE.match(cur) and not cur.startswith(" ") and cur.strip().startswith(("#", "|", "```", ">")):
                    break
                block.append(cur)
                i += 1
            out.append(_render_list(block))
            continue
        # Absatz
        para = []
        while i < len(lines) and lines[i].strip() and not lines[i].strip().startswith(("#", "```", "|", ">")) \
                and not _LIST_RE.match(lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append("<p>" + inline(" ".join(para)) + "</p>")
    return "\n".join(out), headings


# ---------------------------------------------------------------------------
# Seite zusammensetzen
# ---------------------------------------------------------------------------

CSS = """
@page { @bottom-center { content: counter(page) " / " counter(pages); font: 9pt -apple-system, "Helvetica Neue", sans-serif; color: #777; } }
@page :first { @bottom-center { content: none; } }
html { -webkit-print-color-adjust: exact; }
body { font: 10.5pt/1.45 -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif; color: #1d1d1f; }
h1 { font-size: 22pt; margin: 0 0 6mm; }
h2 { font-size: 15pt; margin: 9mm 0 3mm; padding-bottom: 1.5mm; border-bottom: 1px solid #ccc; break-after: avoid; }
h2.chapter { break-before: page; margin-top: 0; }
h3 { font-size: 12pt; margin: 6mm 0 2mm; break-after: avoid; }
h4 { font-size: 10.5pt; margin: 5mm 0 2mm; break-after: avoid; }
p, li { orphans: 3; widows: 3; }
ul, ol { padding-left: 6mm; margin: 2mm 0; }
li { margin: 0.8mm 0; }
a { color: #0a55c2; text-decoration: none; }
code { font-family: Menlo, monospace; font-size: 0.86em; background: #f2f2f4; padding: 0 2px; border-radius: 3px; }
pre { background: #f5f5f7; border: 1px solid #e2e2e6; border-radius: 4px; padding: 3mm; overflow-wrap: anywhere;
      white-space: pre-wrap; break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 8.3pt; line-height: 1.35; }
table { border-collapse: collapse; width: 100%; margin: 3mm 0; font-size: 9pt; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th, td { border: 1px solid #cfcfd4; padding: 1.4mm 2mm; vertical-align: top; text-align: left; overflow-wrap: anywhere; }
th { background: #eef0f4; }
blockquote { margin: 3mm 0; padding: 1mm 4mm; border-left: 3px solid #0a55c2; background: #f3f7fd; }
hr { border: none; border-top: 1px solid #ddd; margin: 5mm 0; }
.title { height: 230mm; display: flex; flex-direction: column; justify-content: center; break-after: page; }
.title .name { font-size: 40pt; font-weight: 700; letter-spacing: -0.5pt; }
.title .sub { font-size: 20pt; color: #444; margin-top: 2mm; }
.title .meta { margin-top: 12mm; color: #666; font-size: 11pt; }
.title .intro { margin-top: 18mm; color: #444; font-size: 10pt; max-width: 150mm; }
.title .intro hr { display: none; }
.toc { break-after: page; }
.toc h2 { border: none; }
.toc ol { list-style: none; padding-left: 0; }
.toc ol ol { padding-left: 6mm; margin: 0.5mm 0 1.5mm; }
.toc li { margin: 0.6mm 0; }
.toc > ol > li > a { font-weight: 600; }
"""


def build_html(md: str, subtitle: str, version: str, today: date) -> str:
    """Vollständige HTML-Seite: Titelseite, Inhaltsverzeichnis, Inhalt (jedes Kapitel auf neuer Seite)."""
    body, headings = markdown_to_html(md)
    # Die erste H1 ersetzt die Titelseite; Kapitel (H2) beginnen jeweils auf einer neuen Seite.
    body = re.sub(r"<h1 [^>]*>.*?</h1>", "", body, count=1)
    # Text vor dem ersten Kapitel (Einleitung, Hinweise) kommt auf die Titelseite,
    # statt allein eine eigene Seite zu belegen.
    cut = body.find("<h2 ")
    intro, body = (body[:cut], body[cut:]) if cut > 0 else ("", body)
    body = body.replace("<h2 ", '<h2 class="chapter" ', 1)  # nur das erste – die übrigen folgen unten
    body = re.sub(r"<h2 (?!class)", '<h2 class="chapter" ', body)
    # Inhaltsverzeichnis aus H2/H3
    toc, open_sub = ["<nav class='toc'><h2>Inhalt</h2><ol>"], False
    for level, text, slug in headings:
        if level == 2:
            if open_sub:
                toc.append("</ol>")
                open_sub = False
            toc.append(f"</li><li><a href='#{html.escape(slug)}'>{text}</a>")
        elif level == 3:
            if not open_sub:
                toc.append("<ol>")
                open_sub = True
            toc.append(f"<li><a href='#{html.escape(slug)}'>{text}</a></li>")
    toc.append(("</ol>" if open_sub else "") + "</li></ol></nav>")
    toc_html = "".join(toc).replace("<ol></li>", "<ol>", 1)
    title = (f"<section class='title'><div class='name'>tv2m4b</div><div class='sub'>{subtitle}</div>"
             f"<div class='meta'>Version {version} · Stand {today:%d.%m.%Y}</div>"
             f"<div class='intro'>{intro}</div></section>")
    return (f"<!doctype html><html lang='de'><head><meta charset='utf-8'><title>tv2m4b – {subtitle}</title>"
            f"<style>{CSS}</style></head><body>{title}{toc_html}{body}</body></html>")


# ---------------------------------------------------------------------------
# HTML → PDF (Qt WebEngine)
# ---------------------------------------------------------------------------

def html_to_pdf(pages: list[tuple[str, Path]]) -> None:
    """HTML-Seiten mit Qt WebEngine als PDF drucken (nacheinander, eine Qt-Anwendung)."""
    from PySide6.QtCore import QMarginsF, QUrl
    from PySide6.QtGui import QPageLayout, QPageSize
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(["build_docs"])
    page = QWebEnginePage()
    # Seitenränder in Millimetern (links, oben, rechts, unten). Qt gibt sie an Chromium
    # weiter; Ränder aus CSS-@page würden ignoriert. Im unteren Rand steht die Seitenzahl
    # (CSS @bottom-center).
    layout = QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                         QMarginsF(18, 18, 18, 20), QPageLayout.Unit.Millimeter)
    errors: list[str] = []
    todo = list(pages)

    def next_page():
        if not todo:
            app.quit()
            return
        html_text, _ = todo[0]
        page.setHtml(html_text, QUrl.fromLocalFile(str(ROOT / "docs") + "/"))

    def loaded(ok: bool):
        if not ok:
            errors.append(f"{todo[0][1].name}: HTML konnte nicht geladen werden")
            todo.pop(0)
            next_page()
            return
        page.printToPdf(str(todo[0][1]), layout)

    def printed(path: str, ok: bool):
        if not ok:
            errors.append(f"{Path(path).name}: PDF-Druck fehlgeschlagen")
        todo.pop(0)
        next_page()

    page.loadFinished.connect(loaded)
    page.pdfPrintingFinished.connect(printed)
    next_page()
    app.exec()
    if errors:
        raise SystemExit("Fehler beim PDF-Bau:\n" + "\n".join(errors))


def main(argv: list[str]) -> int:
    from tv2m4b import __version__

    out_dir = Path(argv[1]) if len(argv) > 1 else ROOT / "build" / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for src, (pdf_name, subtitle) in DOCS.items():
        md = (ROOT / "docs" / src).read_text(encoding="utf-8")
        page_html = build_html(md, subtitle, __version__, date.today())
        (out_dir / pdf_name.replace(".pdf", ".html")).write_text(page_html, encoding="utf-8")  # zur Kontrolle
        jobs.append((page_html, out_dir / pdf_name))
    html_to_pdf(jobs)
    for _, pdf in jobs:
        pdf.chmod(0o644)  # Qt schreibt 0600 – in App und DMG sollen alle Benutzer lesen dürfen
        print(f"PDF: {pdf} ({pdf.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
