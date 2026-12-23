"""Print the selected handoff list as a compact PICU Face Page."""
from __future__ import annotations

from datetime import datetime
from copy import deepcopy
from html import escape
from io import BytesIO
import re

from lab_windows import clock, display_clock
from print_time import eastern_print_time
from safety_cover import COVER_COLUMNS, COVER_LEGEND, safety_cover_rows


COVER_RENDERER_VERSION = "6.170-face-page-v11"
COVER_TITLE = "PICU Face Page"
_WIDTH = 792
_HEIGHT = 612
_MARGIN = 18
_COL_WIDTHS = (38, 37, 54, 78, 34, 31, 54, 60, 48, 61, 37, 80, 36, 28, 32, 48)
_TABLE_TOP = _HEIGHT - 47
_TABLE_HEIGHT = _TABLE_TOP - 45
_PLANS = ((8.5, 9.8, 1.5), (8.5, 9.7, .8), (8, 9.2, .8),
          (7.5, 8.7, .6), (7, 8.2, .6))
_RED = "#B42318"
_DARK = "#243B53"


def _validated_rows(sheets: list[dict], printed_at: datetime | None) -> list[dict]:
    from models import validate_sheet
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= 100:
        raise ValueError("Select between 1 and 100 handoffs to print.")
    for sheet in sheets:
        validate_sheet(sheet)
    if len({sheet["room"] for sheet in sheets}) != len(sheets):
        raise ValueError("A room cannot be included twice in one print packet.")
    return safety_cover_rows(sheets, printed_at)


def _display_text(value: str) -> str:
    """Keep missing values compact without changing stored clinical data."""
    value = re.sub(r"\bNot recorded\b", "-", str(value))
    return re.sub(r"\bUnknown\b", "?", value)


def _cell_text(row: dict, key: str) -> str:
    value = str(row[key])
    if key == "room":
        return value
    if key == "primary_diagnosis" and value not in {"Unknown", "Not recorded"}:
        return value
    return _display_text(value)


def _cell_markup(row: dict, key: str) -> str:
    from exports import _pdf_text
    value = _cell_text(row, key)
    lines = value.splitlines() or [""]
    rendered = []
    for line in lines:
        text = escape(_pdf_text(line))
        if key in {"central_line", "capd", "central_days", "capd_score"} and "!" in line:
            text = '<font color="' + _RED + '"><b>' + text + '</b></font>'
        elif key == "room" or (key == "daily_cxr" and line == "Yes"):
            text = "<b>" + text + "</b>"
        rendered.append(text)
    return "<br/>".join(rendered)


def _make_table(rows: list[dict], plan: tuple):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import LongTable, Paragraph, TableStyle

    class FaceTable(LongTable):
        def _splitCell(self, value, style, oldHeight, newHeight, width):
            parts = super()._splitCell(value, style, oldHeight, newHeight, width)
            if (parts and parts[0] and not parts[1]
                    and isinstance(value, (tuple, list))
                    and any(getattr(item, '_face_identifier', False) for item in value)):
                # ReportLab remeasures the repeated identifier before placing
                # the continuation, so wrapped room/age text cannot overlap.
                return parts[0], deepcopy(tuple(value))
            return parts

    font_size, leading, padding = plan
    body = ParagraphStyle("FaceBody", fontName="Helvetica", fontSize=font_size,
                          leading=leading, textColor=colors.HexColor(_DARK))
    centered = ParagraphStyle("SafetyCentered", parent=body, alignment=TA_CENTER)
    header = ParagraphStyle("FaceHeader", parent=body, fontName="Helvetica-Bold",
                            fontSize=min(font_size, 9), leading=leading, alignment=TA_CENTER,
                            splitLongWords=False)
    data = [[Paragraph(escape(label).replace("CAPD Order/Score", "CAPD<br/>Order/Score")
                       .replace("Med Dosing Weight", "Med Dosing<br/>Weight"), header)
             for _, label in COVER_COLUMNS]]
    for row in rows:
        cells = []
        for key, _ in COVER_COLUMNS:
            cell = Paragraph(_cell_markup(row, key), body if key == "room" else centered)
            if key in {"room", "age", "dosing_weight"}:
                cell._face_identifier = True
            cells.append(cell)
        data.append(cells)
    table = FaceTable(data, colWidths=_COL_WIDTHS, repeatRows=1,
                      splitByRow=1, splitInRow=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6EEF5")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F8FA")]),
        ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#C1CDD8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), padding),
        ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
        ("TOPPADDING", (0, 0), (-1, 0), padding + 2),
        ("BOTTOMPADDING", (0, 0), (-1, 0), padding + 2),
    ]))
    return table


def _pdf_layout(rows: list[dict]):
    """Use the largest measured style that keeps the complete list together."""
    width, height = _WIDTH - 2 * _MARGIN, _TABLE_HEIGHT
    for plan in _PLANS:
        table = _make_table(rows, plan)
        _, needed = table.wrap(width, height)
        if needed <= height:
            return [table], plan
    # Very long entries or an unusually large census retain every word on
    # continuation pages. Do not truncate cell text or shrink below 7 pt.
    plan = _PLANS[2]
    table = _make_table(rows, plan)
    pages = []
    pending = [table]
    while pending:
        current = pending.pop(0)
        _, needed = current.wrap(width, height)
        if needed <= height:
            pages.append(current)
            continue
        pieces = current.split(width, height)
        if len(pieces) < 2:
            raise ValueError("The PICU Face Page table could not fit within the page.")
        pages.append(pieces[0])
        pending[0:0] = pieces[1:]
        if len(pages) > 1000:
            raise ValueError("The PICU Face Page table contains too many pages.")
    return pages, plan


def _pdf_tables(rows: list[dict]):
    return _pdf_layout(rows)[0]


def draw_safety_cover(canvas, sheets: list[dict], printed_at: datetime | None = None) -> int:
    """Draw the complete front section and advance to a new patient page."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    with display_clock(printed_at) as instant:
        rows = _validated_rows(sheets, instant)
        pages = _pdf_tables(rows)
        stamp = eastern_print_time(instant)
        legend = Paragraph("<br/>".join(escape(line) for line in COVER_LEGEND),
                           ParagraphStyle("FaceLegend", fontName="Helvetica", fontSize=6.8,
                                          leading=8.5, textColor=colors.HexColor("#526777")))
        _, legend_height = legend.wrap(_WIDTH - 2 * _MARGIN, 20)
        if legend_height > 20:
            raise ValueError("The PICU Face Page legend is too long for the page.")
        for number, table in enumerate(pages, 1):
            canvas.saveState()
            canvas.setFillColor(colors.HexColor(_DARK))
            canvas.setFont("Helvetica-Bold", 14)
            canvas.drawString(_MARGIN, _HEIGHT - 27, COVER_TITLE)
            canvas.setFont("Helvetica", 8)
            count_text = str(len(rows)) + (" patient" if len(rows) == 1 else " patients")
            if len(pages) > 1:
                count_text += " | Page " + str(number) + "/" + str(len(pages))
            canvas.drawString(_MARGIN + 116, _HEIGHT - 27, count_text)
            canvas.drawRightString(_WIDTH - _MARGIN, _HEIGHT - 27, "Print prepared: " + stamp)
            _, table_height = table.wrap(_WIDTH - 2 * _MARGIN, _TABLE_HEIGHT)
            table.drawOn(canvas, _MARGIN, _TABLE_TOP - table_height)
            legend.drawOn(canvas, _MARGIN, 14)
            canvas.restoreState()
            canvas.showPage()
        return len(pages)


def safety_cover_pdf(sheets: list[dict], printed_at: datetime | None = None) -> bytes:
    from reportlab.pdfgen import canvas
    output = BytesIO()
    document = canvas.Canvas(output, pagesize=(_WIDTH, _HEIGHT), pageCompression=1)
    document.setTitle(COVER_TITLE)
    document.setAuthor("")
    draw_safety_cover(document, sheets, printed_at)
    document.save()
    return output.getvalue()


def _html_day(entry: dict, *, central: bool) -> str:
    day = entry.get("days")
    flagged = central and day is not None and day >= 10
    unknown = "?" if central else "Day unk"
    value = unknown if day is None else str(day) + (" !" if flagged else "")
    attrs = ' class="safety-day' + (' safety-alert' if flagged else '') + '"'
    if entry.get("insertion_date"):
        attrs += (' data-line-insertion="' + escape(entry["insertion_date"], quote=True)
                  + '" data-line-day-only="true" data-line-unknown="' + unknown + '"')
        if central:
            attrs += ' data-line-alert-day="10"'
    return "<span" + attrs + ">" + escape(value) + "</span>"


def _html_cell(row: dict, key: str) -> str:
    if key in {"central_line", "central_days", "foley_days"}:
        central = key != "foley_days"
        entries = row["central_lines"] if central else row["foleys"]
        if entries:
            values = []
            for entry in entries:
                day = _html_day(entry, central=central)
                values.append((escape(_display_text(entry["type"])) + " " + day)
                              if key == "central_line" else day)
            # A failed second source can coexist with usable devices. Retain
            # its Unknown row after the known, correctly paired line entries.
            if row.get("device_data_unknown") and str(row[key]).splitlines()[-1] == "Unknown":
                if len(str(row[key]).splitlines()) > len(entries):
                    values.append("?")
            return "<br>".join(values)
    text = _cell_text(row, key)
    value = "<br>".join(escape(line) for line in text.splitlines())
    if key in {"capd", "capd_score"} and row.get("capd_alert"):
        return '<span class="safety-alert">' + value + "</span>"
    if key == "daily_cxr" and row[key] == "Yes":
        return '<strong>' + value + '</strong>'
    return value


def safety_cover_html(sheets: list[dict], printed_at: datetime | None = None) -> str:
    with display_clock(printed_at) as instant:
        rows = _validated_rows(sheets, instant)
        _, (font_size, leading, padding) = _pdf_layout(rows)
        metrics = (' style="--face-font:' + format(font_size, 'g') + 'pt;--face-leading:'
                   + format(leading, 'g') + 'pt;--face-pad:' + format(padding, 'g')
                   + 'pt;--face-header:' + format(min(font_size, 9), 'g') + 'pt"')
        columns = "".join('<col style="width:' + format(width / sum(_COL_WIDTHS) * 100, ".3f") + '%">'
                          for width in _COL_WIDTHS)
        heading = "".join("<th scope=\"col\">"
                          + escape(label).replace("CAPD Order/Score", 'CAPD<br><span class="face-header-nowrap">Order/Score</span>')
                                         .replace("Med Dosing Weight", "Med Dosing<br>Weight")
                          + "</th>" for _, label in COVER_COLUMNS)
        body = "".join("<tr>" + "".join('<td class="face-' + key + '">' + _html_cell(row, key) + "</td>"
                                          for key, _ in COVER_COLUMNS) + "</tr>" for row in rows)
        legend = "<br>".join(escape(line) for line in COVER_LEGEND)
        count_text = str(len(rows)) + (" patient" if len(rows) == 1 else " patients")
        return '''<style>
.safety-cover{width:10.5in;max-width:100%;font-family:Arial,sans-serif;color:#243b53;background:white;margin:0 auto 24px}
.safety-cover-header{display:flex;align-items:baseline;gap:12pt;margin-bottom:12pt}
.safety-cover h1{font-size:14pt;line-height:17pt;margin:0}.safety-cover-count{font-size:8pt}
.safety-cover-meta{margin-left:auto;font-size:8pt;white-space:nowrap}
.safety-cover table{width:100%;border-collapse:collapse;table-layout:fixed}
.safety-cover th,.safety-cover td{border:0;outline:.45pt solid #c1cdd8;outline-offset:-.225pt;padding:var(--face-pad) 2pt;vertical-align:top;font-size:var(--face-font);line-height:var(--face-leading);text-align:center;overflow-wrap:anywhere}
.safety-cover th{background:#e6eef5;font-size:var(--face-header);padding-top:calc(var(--face-pad) + 2pt);padding-bottom:calc(var(--face-pad) + 2pt)}.safety-cover .face-header-nowrap{white-space:nowrap;overflow-wrap:normal}
.safety-cover td.face-room{font-weight:bold;text-align:left}.safety-cover tbody tr:nth-child(even){background:#f5f8fa}
.safety-cover .safety-alert{color:#b42318;font-weight:bold}.safety-cover-legend{font-size:6.8pt;line-height:8.5pt;margin-top:7pt;color:#526777}
@media print{.safety-cover{width:100%;break-after:page;page-break-after:always;margin:0}.safety-cover thead{display:table-header-group}.safety-cover tr{break-inside:avoid}.safety-cover th,.safety-cover tr{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
</style><section class="safety-cover" aria-label="PICU Face Page"''' + metrics + '''><div class="safety-cover-header"><h1>''' + COVER_TITLE + '''</h1>
<span class="safety-cover-count">''' + count_text + '''</span><span class="safety-cover-meta"><span data-print-label>Print prepared: </span><span data-print-time>''' + escape(eastern_print_time(instant)) + '''</span></span></div>
<table><colgroup>''' + columns + "</colgroup><thead><tr>" + heading + "</tr></thead><tbody>" + body + '''</tbody></table>
<div class="safety-cover-legend">''' + legend + "</div></section>"
