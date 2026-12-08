"""Synthetic checks for the compact PICU face page and selected print packets."""
from copy import deepcopy
from datetime import datetime, timedelta
from html import unescape
from io import BytesIO
import re

import fitz
import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from anthropometrics import clean_field, empty_anthropometrics
from capd import parse_capd
from devices import parse_devices
from exports import download_payload, handoff_pdf, handoffs_html, handoffs_pdf
from import_review import diagnostic
from lab_windows import EASTERN, display_clock
from labs import parse_labs
from models import new_sheet, validate_sheet
from noninvasive import parse_respiratory
from pdf_cache import SessionPdfCache, cached_handoffs_pdf
from print_feedback import PREPARATION_KEY, preparation_signature
from safety_cover import COVER_COLUMNS, safety_cover_rows
from safety_cover_render import draw_safety_cover, safety_cover_html, safety_cover_pdf
from test_callbacks import app
from viral import parse_viral_panel
from vitals import parse_vitals


NOW = datetime(2026, 12, 7, 9, 0, tzinfo=EASTERN)
TITLE = "PICU Face Page"


def patient(room="P4102", *, central=False, multiple=False, foley=False,
            capd=None, ordered=None, central_date="11/28/26", support=None, airway_text=None,
            age="", diagnosis=None, cxr_frequency=None, mrsa=None, rvp=None, therapy=None):
    result = new_sheet(room)
    result["fields"]["Diagnoses"] = "SYNTHETIC_BODY_" + room if diagnosis is None else diagnosis
    if age:
        result["anthropometrics"] = empty_anthropometrics()
        result["anthropometrics"]["age"] = clean_field("age", age)
    devices = []
    if central:
        devices.append("CVC " + central_date + " Right Internal Jugular-Site Assessment: Clean")
    if multiple:
        devices.append("PICC 12/04/26 Left Arm-Site Assessment: Clean")
    if foley:
        devices.append("Urethral Catheter 12/05/26 Non-latex 8 Fr-Site Assessment: Clean")
    if airway_text:
        devices.append(airway_text)
    if devices:
        parsed = parse_devices("\n".join(devices))
        assert not parsed.error
        result["devices"] = parsed.data
    if capd is not None:
        result["neuro_vitals"]["y"] = parse_capd("CAPD: " + str(capd)).rows
    if ordered is not None or cxr_frequency is not None or therapy is not None:
        result["active_orders"] = {
            "schema": 1, "rows": [], "capd_ordered": ordered if ordered is not None else False,
        }
        if cxr_frequency is not None:
            result["active_orders"]["rows"].append({
                "category": "imaging", "name": "XR Chest 1 View",
                "frequency": cxr_frequency, "duration": "Until discontinued",
            })
        if therapy is not None:
            result["active_orders"]["therapy_orders"] = list(therapy)
    if mrsa is not None:
        parsed = parse_labs("LABS:\nMRSADNA\t" + mrsa + "\t12/07/2026 0700")
        assert not parsed.error
        result["labs"] = parsed.data
    if rvp is not None:
        parsed = parse_viral_panel("Respiratory Viral Panel:\n" + rvp)
        assert not parsed.error
        result["viral_panel"] = parsed.data
    if support is not None:
        add_support(result, support)
    validate_sheet(result)
    return result


def add_support(sheet, support):
    blocks = {
        "Vent": ("Vent Mode: Volume Targeted Pressure Control - PS\n"
                 "Resp Rate (Set): 16\nFiO2 (%): 35 %", None),
        "HFNC": (None, "O2 Delivery Method: High Flow Nasal Cannula\n"
                 "O2 Flow Rate (L/min): 12\nFiO2 (%): 30 %"),
        "BiPAP": ("Vent Mode: Bilevel Non Invasive Ventilation",
                  "IPAP (cm H2O): 12\nEPAP (cm H2O): 6\nFiO2 (%): 35 %"),
        "HFNC/BiPAP": ("Vent Mode: Bilevel Non Invasive Ventilation",
                       "O2 Delivery Method: High Flow Nasal Cannula\nO2 Flow Rate (L/min): 12\n"
                       "IPAP (cm H2O): 12\nEPAP (cm H2O): 6\nFiO2 (%): 35 %"),
    }
    parsed = parse_respiratory(*blocks[support])
    assert not parsed.error
    sheet["ventilation"] = parsed.invasive
    sheet["noninvasive"] = parsed.devices


def page_texts(payload):
    return [page.extract_text() or "" for page in PdfReader(BytesIO(payload)).pages]


def compact(text):
    return re.sub(r"\s+", "", text)


def html_text(value):
    return unescape(re.sub(r"<[^>]+>", " ", value))


def html_cover_cells(value):
    body = re.search(r"<tbody[^>]*>(.*?)</tbody>", value, re.S).group(1)
    return [[" ".join(html_text(cell).split())
             for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)]


def html_cover_records(value):
    return [dict(zip((key for key, _ in COVER_COLUMNS), row)) for row in html_cover_cells(value)]


def epic_range_fio2_patient(value):
    sheet = patient("R9001", diagnosis="Bronchiolitis")
    observed = parse_vitals("FiO2 (%): " + value)
    support = parse_respiratory(None, "O2 Delivery Method: High Flow Nasal Cannula\n"
                                "O2 Flow Rate (L/min): 16\nFiO2 (%): 60 %")
    assert not observed.error and not support.error
    sheet["vitals"] = observed.rows
    sheet["ventilation"], sheet["noninvasive"] = support.invasive, support.devices
    validate_sheet(sheet)
    return sheet


def pdf_face_fio2(payload, room="R9001"):
    with fitz.open(stream=payload, filetype="pdf") as document:
        words = document[0].get_text("words")
        heading = next(word for word in words if word[4] == "FiO2")
        center = (heading[0] + heading[2]) / 2
        room_word = next(word for word in words if word[4] == room)
        values = [word[4] for word in words
                  if abs(word[1] - room_word[1]) < 2 and word[0] <= center <= word[2]]
        assert len(values) == 1
        return values[0]


def pdf_face_last_cells(payload):
    with fitz.open(stream=payload, filetype="pdf") as document:
        words = document[0].get_text("words")
        header = [next(word for word in words if word[4] == label) for label in ("Daily", "CXR")]
        center = (min(word[0] for word in header) + max(word[2] for word in header)) / 2
        rooms = [word for word in words if re.fullmatch(r"[PR]\d{4}", word[4])]
        result = []
        for room in rooms:
            values = [word[4] for word in words
                      if abs(word[1] - room[1]) < 2 and word[0] <= center <= word[2]]
            assert len(values) == 1
            result.append((room[4], values[0]))
        return result


def typical_census(count):
    diagnoses = (
        "RSV bronchiolitis", "Status epilepticus", "Diabetic ketoacidosis",
        "Acute hypoxemic respiratory failure from respiratory syncytial virus bronchiolitis requiring invasive ventilation",
        "Septic shock with acute kidney injury",
        "Postoperative monitoring after repair of congenital heart disease",
        "Severe asthma exacerbation", "Traumatic brain injury",
        "Acute on chronic respiratory failure", "Community-acquired pneumonia",
    )
    ages = ("10 days", "8 months", "4 years", "15 years", "2 years 4 months")
    return [patient(
        "R" + str(2000 + index), age=ages[index % len(ages)],
        diagnosis=diagnoses[index % len(diagnoses)], central=index % 3 == 0 or index % 11 == 0,
        multiple=index % 11 == 0, foley=index % 5 == 0, capd=index % 10,
        ordered=index % 2 == 0,
        cxr_frequency=("Daily", "QD", "Weekly", "PRN")[index % 4],
        support=("Vent", "HFNC", "BiPAP", None)[index % 4],
        mrsa=("Not Detected", "Detected(A)", "Pending", None)[index % 4],
        rvp=("RESPSYNVRNA\tDetected\t12/07/2026 0700",
             "HUMRHINENRNA\tDetected\t12/07/2026 0700",
             "RVP\tNegative\t12/07/2026 0700", None)[index % 4],
        therapy=(("PT", "OT"), ("PT",), ("OT",), ())[index % 4],
        airway_text="ETT 12/06/26 4.5 mm-Secured at (cm): 15 cm" if index % 4 == 0 else None,
    ) for index in range(count)]


@pytest.mark.parametrize("count", [1, 2])
def test_direct_packets_start_with_one_cover_then_selected_patient_pages(count):
    sheets = [patient("P4104", capd=0, ordered=True),
              patient("P4102", central=True, capd=9, ordered=False)][:count]
    before = deepcopy(sheets)
    pages = page_texts(handoffs_pdf(sheets, NOW))
    assert len(pages) == count + 1
    assert TITLE in pages[0]
    selected = [sheet["room"] for sheet in sheets]
    assert re.findall(r"\bP410[24]\b", pages[0]) == selected
    for index, room in enumerate(selected, 1):
        assert compact(pages[0]).count("SYNTHETIC_BODY_" + room) == 1
        assert "SYNTHETIC_BODY_" + room in compact(pages[index])
        assert TITLE not in pages[index]
    assert sheets == before


def test_single_patient_export_keeps_one_page_without_cover():
    sheet = patient(capd=0)
    pages = page_texts(handoff_pdf(sheet, NOW))
    assert len(pages) == 1
    assert TITLE not in pages[0]
    assert "SYNTHETIC_BODY_P4102" in compact(pages[0])
    packet = page_texts(handoffs_pdf([sheet], NOW, include_safety_cover=False))
    assert len(packet) == 1 and TITLE not in packet[0]


def test_draw_cover_emits_complete_pages_without_an_extra_blank_page():
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(792, 612))
    count = draw_safety_cover(pdf, [patient()], NOW)
    assert count == 1
    pdf.drawString(40, 550, "SYNTHETIC_FOLLOWING_PAGE")
    pdf.showPage()
    pdf.save()
    pages = page_texts(output.getvalue())
    assert len(pages) == count + 1
    assert TITLE in pages[0]
    assert "SYNTHETIC_FOLLOWING_PAGE" in pages[1]


def test_cached_packet_matches_direct_cover_and_keeps_patient_reports_separate():
    sheets = [patient("P4104", capd=0, ordered=True),
              patient("P4102", central=True, multiple=True, foley=True, capd=9)]
    before = deepcopy(sheets)
    cache = SessionPdfCache()
    reports = []
    direct = page_texts(handoffs_pdf(sheets, NOW))
    cached = page_texts(cached_handoffs_pdf(
        sheets, cache, NOW, include_safety_cover=True, on_report=reports.append))
    assert len(direct) == len(cached) == 3
    assert compact(direct[0]) == compact(cached[0])
    for index, sheet in enumerate(sheets, 1):
        assert "SYNTHETIC_BODY_" + sheet["room"] in compact(direct[index])
        assert "SYNTHETIC_BODY_" + sheet["room"] in compact(cached[index])
    assert len(reports) == len(sheets)
    assert sum(report["page_count"] for report in reports) == 2
    assert cache.stats["builds"] == 2
    assert sheets == before
    without_cover = page_texts(cached_handoffs_pdf(sheets, cache, NOW))
    assert len(without_cover) == 2
    assert all(TITLE not in page for page in without_cover)
    assert cache.stats["builds"] == 2 and cache.stats["hits"] >= 2


def test_cached_patient_bodies_can_be_reused_while_cover_print_time_refreshes():
    sheets = [patient(capd=0, ordered=True)]
    cache = SessionPdfCache()
    first = page_texts(cached_handoffs_pdf(sheets, cache, NOW, include_safety_cover=True))
    second_time = NOW + timedelta(minutes=7)
    second = page_texts(cached_handoffs_pdf(
        sheets, cache, second_time, include_safety_cover=True))
    assert len(first) == len(second) == 2
    assert first[0] != second[0]
    assert compact(second[0]) == compact(page_texts(safety_cover_pdf(sheets, second_time))[0])
    assert cache.stats["builds"] == 1 and cache.stats["hits"] >= 1


@pytest.mark.parametrize("use_cache", [False, True])
def test_lazy_download_refreshes_device_days_at_print_time_across_midnight(use_cache):
    before = datetime(2026, 12, 7, 23, 59, tzinfo=EASTERN)
    after = before + timedelta(minutes=2)
    sheets = [patient(central=True, central_date="12/07/26")]
    original = deepcopy(sheets)
    cache = SessionPdfCache() if use_cache else None
    with display_clock(before):
        generate = download_payload(sheets, "pdf", pdf_cache=cache, include_safety_cover=True)
    with display_clock(after):
        pages = page_texts(generate())
    assert len(pages) == 2
    assert safety_cover_rows(sheets, before)[0]["central_days"] == "1"
    assert safety_cover_rows(sheets, after)[0]["central_days"] == "2"
    assert compact(pages[0]) == compact(page_texts(safety_cover_pdf(sheets, after))[0])
    assert sheets == original


@pytest.mark.parametrize("kind,use_cache", [("pdf", False), ("pdf", True), ("html", False)])
def test_download_payload_cover_flag_is_explicit_and_default_stays_off(kind, use_cache):
    sheets = [patient()]
    cache = SessionPdfCache() if use_cache else None
    with display_clock(NOW):
        plain = download_payload(sheets, kind, pdf_cache=cache)()
        covered = download_payload(sheets, kind, pdf_cache=cache, include_safety_cover=True)()
    if kind == "pdf":
        plain_pages, covered_pages = page_texts(plain), page_texts(covered)
        assert len(plain_pages) == 1 and len(covered_pages) == 2
        assert TITLE not in plain_pages[0] and TITLE in covered_pages[0]
    else:
        assert TITLE not in html_text(plain.decode())
        assert html_text(covered.decode()).count(TITLE) == 1


def test_html_cover_is_first_shows_all_columns_and_does_not_repeat_between_patients():
    sheets = [patient("P4104", central=True, capd=9, ordered=True),
              patient("P4102", capd=0, ordered=False)]
    before = deepcopy(sheets)
    document = handoffs_html(sheets, NOW)
    text = html_text(document)
    assert text.count(TITLE) == 1
    assert text.index(TITLE) < text.index("SYNTHETIC_BODY_P4104") < text.index("SYNTHETIC_BODY_P4102")
    cover = safety_cover_html(sheets, NOW)
    cover_text = compact(html_text(cover))
    for _, heading in COVER_COLUMNS:
        assert compact(heading) in cover_text
    assert "<thead" in cover.lower()
    assert re.search(r"(?:page-break-after\s*:\s*always|break-after\s*:\s*page)", document)
    assert TITLE not in html_text(handoffs_html(sheets, NOW, include_safety_cover=False))
    assert sheets == before


def test_multiline_central_access_keeps_each_device_paired_with_its_own_day():
    sheets = [patient(central=True, multiple=True, foley=True, capd=9, ordered=True)]
    row = safety_cover_rows(sheets, NOW)[0]
    access = row["central_access"].splitlines()
    days = row["central_days"].splitlines()
    assert len(access) == len(days) == 2
    assert days == ["10 !", "4"]
    document = fitz.open(stream=safety_cover_pdf(sheets, NOW), filetype="pdf")
    try:
        words = document[0].get_text("words")
        room_y = next(word[1] for word in words if word[4] == "P4102")
        for label, day in zip(access, days):
            label_words = [word for word in words if word[4] == label and word[1] >= room_y - 2]
            day_words = [word for word in words if word[4] == day.split()[0] and word[1] >= room_y - 2]
            assert label_words and day_words
            assert any(abs(left[1] - right[1]) < 2 and right[0] > left[0]
                       for left in label_words for right in day_words)
        assert "3" in {word[4] for word in words if word[1] >= room_y - 2}
    finally:
        document.close()


def test_capd_zero_remains_visible_and_nine_has_a_printed_alert():
    sheets = [patient("P4102", capd=0, ordered=True), patient("P4104", capd=9, ordered=False)]
    before = deepcopy(sheets)
    rows = safety_cover_rows(sheets, NOW)
    assert rows[0]["capd_score"] == "0" and rows[0]["capd_alert"] is False
    assert rows[1]["capd_score"] == "9 !" and rows[1]["capd_alert"] is True
    text = compact(page_texts(safety_cover_pdf(sheets, NOW))[0])
    assert "Yes/0" in text and "No/9!" in text
    assert sheets == before


def test_combined_cvl_and_capd_cells_refresh_days_and_alerts_without_losing_line_types():
    before_time = datetime(2026, 12, 6, 23, 59, tzinfo=EASTERN)
    after_time = before_time + timedelta(minutes=2)
    original = patient(central=True, multiple=True, capd=9, ordered=True)
    before = deepcopy(original)
    changed = deepcopy(original)
    changed["neuro_vitals"]["y"] = parse_capd("CAPD: 0").rows
    validate_sheet(changed)
    old_html = handoffs_html([original], before_time)
    new_html = handoffs_html([changed], after_time)
    old_row = html_cover_records(old_html)[0]
    new_row = html_cover_records(new_html)[0]
    assert old_row["central_line"] == "CVL 9 PICC 3"
    assert new_row["central_line"] == "CVL 10 ! PICC 4"
    assert old_row["capd"] == "Yes/9 !" and new_row["capd"] == "Yes/0"
    body = re.search(r"<tbody[^>]*>(.*?)</tbody>", new_html, re.S).group(1)
    raw_cells = re.findall(r"<td[^>]*>(.*?)</td>", body, re.S)
    columns = [key for key, _ in COVER_COLUMNS]
    line_cell = raw_cells[columns.index("central_line")]
    paired = re.findall(r"(CVL|PICC)\s*<span([^>]*)>([^<]+)</span>", line_cell)
    assert [(kind, text) for kind, _, text in paired] == [("CVL", "10 !"), ("PICC", "4")]
    for (kind, attrs, _), date in zip(paired, ("2026-11-28", "2026-12-04")):
        assert 'data-line-insertion="' + date + '"' in attrs
        assert 'data-line-day-only="true"' in attrs and 'data-line-alert-day="10"' in attrs
        assert ("safety-alert" in attrs) == (kind == "CVL")
    assert "safety-alert" not in raw_cells[columns.index("capd")]
    assert "window.addEventListener('beforeprint', updateLineDays)" in new_html
    with fitz.open(stream=safety_cover_pdf([changed], after_time), filetype="pdf") as document:
        spans = [span for block in document[0].get_text("dict")["blocks"]
                 for line in block.get("lines", []) for span in line["spans"]]
        assert any("CVL10!" in compact(span["text"]) and span["color"] == 0xB42318 for span in spans)
        assert any("Yes/0" in span["text"] and span["color"] != 0xB42318 for span in spans)
    assert original == before


def test_respiratory_screening_and_therapy_values_stay_with_each_selected_room_in_all_exports():
    first = patient("P4102", age="8 months", diagnosis="Bronchiolitis", support="HFNC",
                    central=True, capd=9, ordered=True, mrsa="Detected(A)", therapy=("PT", "OT"),
                    rvp="RESPSYNVRNA\tDetected\t12/07/2026 0700\nHUMRHINENRNA\tDetected\t12/07/2026 0700",
                    cxr_frequency="Daily")
    second = patient("P4104", age="3 years", diagnosis="Status epilepticus", support="BiPAP",
                     multiple=True, capd=0, ordered=False, mrsa="Not Detected", therapy=("OT",),
                     rvp="RVP\tNegative\t12/07/2026 0700", cxr_frequency="Weekly")
    sheets = [second, first]
    before = deepcopy(sheets)
    keys = ("room", "respiratory_support", "fio2", "central_line", "capd", "mrsa_screen", "rvp", "pt_ot", "daily_cxr")
    expected = [
        ["P4104", "BIPAP 12/6", "35%", "PICC 4", "No/0", "Neg", "Neg", "OT", "No"],
        ["P4102", "HFNC 12L", "30%", "CVL 10 !", "Yes/9 !", "Pos", "RSV, Rhino/entero", "PT/OT", "Yes"],
    ]
    rows = html_cover_records(handoffs_html(sheets, NOW))
    assert [[row[key] for key in keys] for row in rows] == expected
    direct = page_texts(handoffs_pdf(sheets, NOW))
    cached = page_texts(cached_handoffs_pdf(sheets, SessionPdfCache(), NOW, include_safety_cover=True))
    assert len(direct) == len(cached) == 3
    assert compact(direct[0]) == compact(cached[0])
    text = compact(direct[0])
    second_row, first_row = text.split("P4104", 1)[1].split("P4102", 1)
    for values, printed in zip(expected, (second_row, first_row)):
        for value in values[1:]:
            assert compact(value) in printed
    selected = html_cover_records(handoffs_html([first], NOW))
    assert len(selected) == 1 and selected[0]["room"] == "P4102"
    assert selected[0]["rvp"] == "RSV, Rhino/entero" and selected[0]["pt_ot"] == "PT/OT"
    assert sheets == before


@pytest.mark.parametrize("count", [25, 30, 35])
def test_typical_twenty_five_plus_patient_face_page_fits_without_losing_rows_or_diagnoses(count):
    sheets = typical_census(count)
    before = deepcopy(sheets)
    payload = safety_cover_pdf(sheets, NOW)
    pages = page_texts(payload)
    assert len(pages) == 1
    assert TITLE in pages[0]
    assert re.findall(r"\bR2\d{3}\b", pages[0]) == [sheet["room"] for sheet in sheets]
    text = compact(pages[0])
    diagnoses = [sheet["fields"]["Diagnoses"] for sheet in sheets]
    for diagnosis in set(diagnoses):
        assert text.count(compact(diagnosis)) == diagnoses.count(diagnosis)
    cells = html_cover_cells(safety_cover_html(sheets, NOW))
    assert len(cells) == count and all(len(row) == 13 for row in cells)
    assert [row[2] for row in cells] == diagnoses
    expected_cxr = ["Yes" if index % 4 < 2 else "No" for index in range(count)]
    assert [row[-1] for row in cells] == expected_cxr
    assert pdf_face_last_cells(payload) == [(sheet["room"], value)
                                             for sheet, value in zip(sheets, expected_cxr)]
    with fitz.open(stream=payload, filetype="pdf") as document:
        page = document[0]
        assert page.rect.width == 792 and page.rect.height == 612
        words = page.get_text("words")
        for left, top, right, bottom, *_ in words:
            assert -0.5 <= left < right <= page.rect.width + 0.5
            assert -0.5 <= top < bottom <= page.rect.height + 0.5
        room_words = [word for word in words if re.fullmatch(r"R2\d{3}", word[4])]
        assert len(room_words) == count
        assert all(first[3] <= second[1] + 0.5 for first, second in zip(room_words, room_words[1:]))
        # This source diagnosis needs two printed lines. Both lines must remain
        # within the correct room's row when the table becomes compact.
        start, end = room_words[3][1], room_words[4][1]
        diagnosis_words = set(diagnoses[3].split())
        row_words = [word for word in words if start - 1 <= word[1] < end - 1
                     and word[4] in diagnosis_words]
        assert len({round(word[1], 1) for word in row_words}) >= 2
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if room_words[0][1] - 1 <= span["bbox"][1] <= room_words[-1][3]:
                        assert span["size"] >= 7
    assert sheets == before


def test_one_hundred_selected_patients_continue_with_repeated_headers_and_no_clipping():
    sheets = [patient("R" + str(1000 + index), capd=index % 10, ordered=index % 2 == 0,
                      age="8 months", diagnosis="Bronchiolitis",
                      airway_text="ETT 12/06/26 4.5 mm-Secured at (cm): 15 cm")
              for index in range(100)]
    before = deepcopy(sheets)
    payload = safety_cover_pdf(sheets, NOW)
    pages = page_texts(payload)
    assert 1 < len(pages) < 15
    assert re.findall(r"\bR1\d{3}\b", "\n".join(pages)) == [sheet["room"] for sheet in sheets]
    for text in pages:
        assert TITLE in text
        for _, heading in COVER_COLUMNS:
            assert compact(heading) in compact(text)
    document = fitz.open(stream=payload, filetype="pdf")
    try:
        for page in document:
            words = page.get_text("words")
            assert words
            for left, top, right, bottom, *_ in words:
                assert -0.5 <= left < right <= page.rect.width + 0.5
                assert -0.5 <= top < bottom <= page.rect.height + 0.5
    finally:
        document.close()
    assert sheets == before


def test_long_single_diagnosis_preserves_all_tokens_and_repeats_room_and_age_on_every_page():
    tokens = ["TOKEN" + str(index).zfill(4) for index in range(300)]
    diagnosis = " ".join("Documented diagnosis " + token + "." for token in tokens)
    sheets = [patient(age="6 years", diagnosis=diagnosis)]
    before = deepcopy(sheets)
    payload = safety_cover_pdf(sheets, NOW)
    pages = page_texts(payload)
    assert len(pages) > 1
    for text in pages:
        assert TITLE in text
        assert re.findall(r"\bP4102\b", text) == ["P4102"]
        assert re.findall(r"\b6y\b", text) == ["6y"]
        for _, heading in COVER_COLUMNS:
            assert compact(heading) in compact(text)
    assert re.findall(r"TOKEN\d{4}", compact("\n".join(pages))) == tokens
    assert html_cover_cells(safety_cover_html(sheets, NOW))[0][2] == diagnosis
    with fitz.open(stream=payload, filetype="pdf") as document:
        for page in document:
            for left, top, right, bottom, *_ in page.get_text("words"):
                assert -0.5 <= left < right <= page.rect.width + 0.5
                assert -0.5 <= top < bottom <= page.rect.height + 0.5
    assert sheets == before


def test_clinical_unicode_diagnosis_prints_supported_glyphs_and_normalized_measurements():
    diagnosis = "β-thalassemia with SpO₂ ≤ 92%"
    sheets = [patient(age="6 years", diagnosis=diagnosis)]
    before = deepcopy(sheets)
    payload = safety_cover_pdf(sheets, NOW)
    pages = page_texts(payload)
    assert len(pages) == 1
    assert "β-thalassemiawithSpO2<=92%" in compact(pages[0])
    assert html_cover_cells(safety_cover_html(sheets, NOW))[0][2] == diagnosis
    with fitz.open(stream=payload, filetype="pdf") as document:
        text = document[0].get_text()
        assert "β-thalassemiawithSpO2<=92%" in compact(text)
        assert not any(glyph in text for glyph in ("\u25a0", "\u25a1", "\ufffd"))
        assert all("ZapfDingbats" not in font[3] for font in document[0].get_fonts())
    assert sheets == before


def test_pdf_and_html_print_exact_face_page_columns_and_preserve_primary_diagnosis():
    diagnosis = "Acute hypoxemic respiratory failure"
    sheets = [patient(support="HFNC/BiPAP", age="2 years 4 months",
                      diagnosis="1. " + diagnosis + "\n2. RSV bronchiolitis",
                      airway_text="ETT 12/06/26 4.5 mm-Secured at (cm): 15 cm")]
    before = deepcopy(sheets)
    assert [key for key, _ in COVER_COLUMNS] == [
        "room", "age", "primary_diagnosis", "respiratory_support", "fio2", "airway_size",
        "central_line", "foley_days", "capd", "mrsa_screen", "rvp", "pt_ot", "daily_cxr",
    ]
    assert [label for _, label in COVER_COLUMNS] == [
        "Room", "Age", "Diagnosis", "Resp support", "FiO2", "Airway", "CVL / Day",
        "Foley d", "CAPD Order/Score", "MRSA", "RVP", "PT/OT", "Daily CXR",
    ]
    cells = html_cover_records(safety_cover_html(sheets, NOW))
    assert [cells[0][key] for key in ("room", "age", "primary_diagnosis", "airway_size")] == [
        "P4102", "2y 4mo", diagnosis, "ETT 4.5 mm",
    ]
    assert cells[0]["respiratory_support"] == "BIPAP 12/6 HFNC 12L"
    assert cells[0]["fio2"] == "35%"
    text = compact(page_texts(safety_cover_pdf(sheets, NOW))[0])
    assert compact("P4102" + "2y 4mo" + diagnosis + "BIPAP 12/6 HFNC 12L" + "35%" + "ETT 4.5 mm") in text
    assert "Diagnosis" in text and "Airway" in text and "Respsupport" in text
    assert "RSVbronchiolitis" not in text and "AHRF" not in text
    assert "15cm" not in text
    assert sheets == before


@pytest.mark.parametrize("frequency,expected", [
    ("Daily", "Yes"), ("QD", "Yes"), ("Weekly", "No"), ("PRN", "No"), (None, "?"),
])
def test_pdf_and_html_daily_cxr_reflect_saved_order_frequency_and_missing_source(frequency, expected):
    sheets = [patient(age="8 months", diagnosis="Bronchiolitis", cxr_frequency=frequency)]
    before = deepcopy(sheets)
    cells = html_cover_cells(safety_cover_html(sheets, NOW))
    assert len(cells[0]) == 13 and cells[0][-1] == expected
    payload = safety_cover_pdf(sheets, NOW)
    assert "DailyCXR" in compact(page_texts(payload)[0])
    assert pdf_face_last_cells(payload) == [("P4102", expected)]
    assert sheets == before


@pytest.mark.parametrize("airway_text,expected", [
    ("[REMOVED] ETT 12/01/26 3.5 mm-Secured at (cm): 10 cm\n"
     "ETT 12/06/26 4.5 mm-Secured at (cm): 15 cm", "ETT 4.5 mm"),
    ("Surgical Airway 12/06/26 Bivona Cuffed 4.0-Site Assessment: Clean", "Trach 4.0"),
])
def test_pdf_and_html_keep_airway_kind_and_reported_size_without_invented_units(airway_text, expected):
    sheet = patient(support="Vent", airway_text=airway_text)
    before = deepcopy(sheet)
    cells = html_cover_records(safety_cover_html([sheet], NOW))
    assert cells[0]["airway_size"] == expected
    text = compact(page_texts(safety_cover_pdf([sheet], NOW))[0])
    assert compact(expected) in text
    assert "3.5mm" not in text
    if expected.startswith("Trach"):
        assert "4.0mm" not in text
    assert sheet == before


def test_hidden_airway_source_does_not_print_retained_size():
    sheet = patient(support="HFNC", airway_text="ETT 12/06/26 4.5 mm-Secured at (cm): 15 cm")
    sheet["import_warnings"] = {
        "cd": [diagnostic("cd", "section_parse_failed")],
        "u": [diagnostic("u", "section_parse_failed", action="devices_hidden")],
    }
    validate_sheet(sheet)
    before = deepcopy(sheet)
    cells = html_cover_records(safety_cover_html([sheet], NOW))
    assert cells[0]["airway_size"] == "?"
    assert cells[0]["respiratory_support"] == "?" and cells[0]["fio2"] == "?"
    text = page_texts(safety_cover_pdf([sheet], NOW))[0]
    assert "HFNC12L" not in compact(text) and "4.5" not in text
    assert sheet == before


def test_missing_demographics_and_excluded_airway_use_compact_missing_marker():
    missing = patient("P4102", diagnosis="")
    excluded = patient("P4104", diagnosis="Bronchiolitis", airway_text="ETT 12/06/26 4.5 mm")
    excluded["devices"]["rows"][0]["include"] = False
    validate_sheet(excluded)
    sheets = [missing, excluded]
    before = deepcopy(sheets)
    cells = html_cover_records(safety_cover_html(sheets, NOW))
    assert [[row[key] for key in ("room", "age", "primary_diagnosis", "airway_size")] for row in cells] == [
        ["P4102", "-", "-", "-"],
        ["P4104", "-", "Bronchiolitis", "-"],
    ]
    text = compact(page_texts(safety_cover_pdf(sheets, NOW))[0])
    assert "P4102---" in text
    assert "P4104-Bronchiolitis" in text
    assert "4.5mm" not in text
    assert sheets == before


def test_removed_ett_reports_last_size_without_implying_current_ventilation():
    sheets = [patient(support="HFNC", age="8 months", diagnosis="Bronchiolitis",
                      airway_text="[REMOVED] ETT 12/01/26 4.5 mm-Secured at (cm): 15 cm")]
    before = deepcopy(sheets)
    row = safety_cover_rows(sheets, NOW)[0]
    assert row["airway_history"] is True
    cells = html_cover_records(safety_cover_html(sheets, NOW))
    assert [cells[0][key] for key in ("room", "age", "primary_diagnosis", "airway_size")] == [
        "P4102", "8mo", "Bronchiolitis", "ETT 4.5 mm",
    ]
    assert cells[0]["respiratory_support"] == "HFNC 12L"
    text = compact(page_texts(safety_cover_pdf(sheets, NOW))[0])
    assert "P41028moBronchiolitisHFNC12L30%ETT4.5mm" in text
    assert sheets == before


def test_thirteen_columns_keep_values_in_order_without_overlap():
    sheets = [patient(central=True, foley=True, capd=9, ordered=True, age="3 years", diagnosis="Bronchiolitis",
                      airway_text="ETT 12/06/26 4.5 mm-Secured at (cm): 15 cm", cxr_frequency="Weekly",
                      support="HFNC", mrsa="Not Detected", therapy=("PT",),
                      rvp="RESPSYNVRNA\tDetected\t12/07/2026 0700")]
    with fitz.open(stream=safety_cover_pdf(sheets, NOW), filetype="pdf") as document:
        words = document[0].get_text("words")
        room_y = next(word[1] for word in words if word[4] == "P4102")
        row_words = [word for word in words if abs(word[1] - room_y) < 2]
        tokens = ["P4102", "3y", "Bronchiolitis", "HFNC", "30%", "ETT", "CVL", "3", "Yes/9", "Neg", "RSV", "PT", "No"]
        anchors = [next(word for word in row_words if word[4] == token) for token in tokens]
        assert all(left[2] < right[0] for left, right in zip(anchors, anchors[1:]))
        assert all(0 <= word[0] < word[2] <= document[0].rect.width for word in row_words)


def test_selected_age_diagnosis_and_airway_values_stay_with_their_own_room():
    first = patient("P4102", age="3 years", diagnosis="Status epilepticus",
                    airway_text="ETT 12/06/26 4.5 mm", cxr_frequency="Daily")
    second = patient("P4104", age="8 months", diagnosis="Bronchiolitis",
                     airway_text="ETT 12/06/26 5.5 mm", cxr_frequency="Weekly")
    before = deepcopy([first, second])
    cells = html_cover_records(safety_cover_html([second, first], NOW))
    assert [[row[key] for key in ("room", "age", "primary_diagnosis", "airway_size")] for row in cells] == [
        ["P4104", "8mo", "Bronchiolitis", "ETT 5.5 mm"],
        ["P4102", "3y", "Status epilepticus", "ETT 4.5 mm"],
    ]
    assert [(row["room"], row["daily_cxr"]) for row in cells] == [("P4104", "No"), ("P4102", "Yes")]
    packet = handoffs_pdf([second], NOW)
    cover = compact(page_texts(packet)[0])
    assert pdf_face_last_cells(packet) == [("P4104", "No")]
    assert "P41048moBronchiolitis" in cover and "ETT5.5mm" in cover
    assert "P4102" not in cover and "4.5mm" not in cover and "Statusepilepticus" not in cover
    assert [first, second] == before


def test_age_diagnosis_and_airway_edits_refresh_cached_packet_and_preparation_signature():
    original = patient(age="8 months", diagnosis="Bronchiolitis", airway_text="ETT 12/06/26 4.5 mm")
    before = deepcopy(original)
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([original], cache, NOW, include_safety_cover=True)
    signature = preparation_signature([original], 1, "synthetic-generation", shared_storage=False)
    changed = deepcopy(original)
    changed["anthropometrics"]["age"] = "9 months"
    changed["fields"]["Diagnoses"] = "Acute hypoxemic respiratory failure"
    changed["devices"] = parse_devices("ETT 12/07/26 5.0 mm").data
    validate_sheet(changed)
    updated_signature = preparation_signature([changed], 1, "synthetic-generation", shared_storage=False)
    second = cached_handoffs_pdf([changed], cache, NOW, include_safety_cover=True)
    assert signature != updated_signature
    assert cache.stats["builds"] == 2
    old_cover, new_cover = compact(page_texts(first)[0]), compact(page_texts(second)[0])
    assert "P41028moBronchiolitis" in old_cover and "ETT4.5mm" in old_cover
    assert "P41029moAcutehypoxemicrespiratoryfailure" in new_cover and "ETT5.0mm" in new_cover
    assert "Bronchiolitis" not in new_cover and "4.5mm" not in new_cover
    assert original == before


def test_daily_cxr_order_edit_refreshes_cached_face_page_and_preparation_signature():
    original = patient(age="8 months", diagnosis="Bronchiolitis", cxr_frequency="Daily")
    before = deepcopy(original)
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([original], cache, NOW, include_safety_cover=True)
    signature = preparation_signature([original], 1, "synthetic-generation", shared_storage=False)
    changed = deepcopy(original)
    changed["active_orders"]["rows"][0]["frequency"] = "Weekly"
    validate_sheet(changed)
    updated_signature = preparation_signature([changed], 1, "synthetic-generation", shared_storage=False)
    second = cached_handoffs_pdf([changed], cache, NOW, include_safety_cover=True)
    assert signature != updated_signature
    assert pdf_face_last_cells(first) == [("P4102", "Yes")]
    assert pdf_face_last_cells(second) == [("P4102", "No")]
    assert html_cover_cells(safety_cover_html([changed], NOW))[0][-1] == "No"
    assert compact(page_texts(second)[0]) == compact(page_texts(handoffs_pdf([changed], NOW))[0])
    assert cache.stats["builds"] == 2
    assert original == before


@pytest.mark.parametrize("field,expected", [
    ("respiratory_support", "BIPAP 12/6"), ("fio2", "45%"),
    ("mrsa_screen", "Pos"), ("rvp", "RSV"), ("pt_ot", "PT/OT"),
])
def test_respiratory_and_screening_edits_refresh_cached_face_page_and_preparation(field, expected):
    original = patient(age="8 months", diagnosis="Bronchiolitis", support="HFNC",
                       mrsa="Not Detected", rvp="RVP\tNegative\t12/07/2026 0700", therapy=())
    before = deepcopy(original)
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([original], cache, NOW, include_safety_cover=True)
    signature = preparation_signature([original], 1, "synthetic-generation", shared_storage=False)
    changed = deepcopy(original)
    if field == "respiratory_support":
        parsed = parse_respiratory("Vent Mode: Bilevel Non Invasive Ventilation",
                                   "IPAP: 12\nEPAP: 6\nFiO2: 30")
        assert not parsed.error
        changed["ventilation"], changed["noninvasive"] = parsed.invasive, parsed.devices
    elif field == "fio2":
        parsed = parse_respiratory(None, "O2 Delivery Method: High Flow Nasal Cannula\n"
                                   "O2 Flow Rate (L/min): 12\nFiO2: 45")
        assert not parsed.error
        changed["ventilation"], changed["noninvasive"] = parsed.invasive, parsed.devices
    elif field == "mrsa_screen":
        parsed = parse_labs("LABS:\nMRSADNA\tDetected(A)\t12/07/2026 0700")
        assert not parsed.error
        changed["labs"] = parsed.data
    elif field == "rvp":
        parsed = parse_viral_panel("Respiratory Viral Panel:\nRESPSYNVRNA\tDetected\t12/07/2026 0700")
        assert not parsed.error
        changed["viral_panel"] = parsed.data
    else:
        changed["active_orders"]["therapy_orders"] = ["PT", "OT"]
    validate_sheet(changed)
    assert html_cover_records(safety_cover_html([original], NOW))[0][field] != expected
    assert html_cover_records(safety_cover_html([changed], NOW))[0][field] == expected
    assert preparation_signature([changed], 1, "synthetic-generation", shared_storage=False) != signature
    second = cached_handoffs_pdf([changed], cache, NOW, include_safety_cover=True)
    old_cover, new_cover = compact(page_texts(first)[0]), compact(page_texts(second)[0])
    assert old_cover != new_cover and compact(expected) in new_cover
    assert new_cover == compact(page_texts(handoffs_pdf([changed], NOW))[0])
    assert cache.stats["builds"] == 2
    assert original == before


@pytest.mark.parametrize("value,expected", [
    ("[60 %] 60 %", "60%"), ("[30 %-60 %] 40 %", "40%"),
])
def test_epic_range_fio2_prints_reported_last_value_and_preserves_detailed_handoff(value, expected):
    sheet = epic_range_fio2_patient(value)
    before = deepcopy(sheet)
    html = handoffs_html([sheet], NOW)
    row = html_cover_records(html)[0]
    assert row["room"] == "R9001" and row["respiratory_support"] == "HFNC 16L"
    assert row["fio2"] == expected
    payload = handoffs_pdf([sheet], NOW)
    pages = page_texts(payload)
    assert len(pages) == 2 and pdf_face_fio2(payload) == expected
    detailed = compact(pages[1])
    assert compact("FiO2 (%): " + value) in detailed
    assert "HFNC|Flow:16|FiO2:60%" in detailed
    assert compact("FiO2 (%): " + value) in compact(html_text(html))
    assert sheet == before


def test_epic_range_fio2_edit_refreshes_cached_packet_and_print_preparation():
    original = epic_range_fio2_patient("[60 %] 60 %")
    before = deepcopy(original)
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([original], cache, NOW, include_safety_cover=True)
    signature = preparation_signature([original], 1, "synthetic-generation", shared_storage=False)
    changed = deepcopy(original)
    observed = parse_vitals("FiO2 (%): [30 %-60 %] 40 %")
    assert not observed.error
    changed["vitals"] = observed.rows
    validate_sheet(changed)
    changed_before = deepcopy(changed)
    assert preparation_signature([changed], 1, "synthetic-generation", shared_storage=False) != signature
    second = cached_handoffs_pdf([changed], cache, NOW, include_safety_cover=True)
    assert pdf_face_fio2(first) == "60%" and pdf_face_fio2(second) == "40%"
    assert html_cover_records(handoffs_html([changed], NOW))[0]["fio2"] == "40%"
    for sheet, cached in ((original, first), (changed, second)):
        assert compact(page_texts(cached)[0]) == compact(page_texts(handoffs_pdf([sheet], NOW))[0])
    detailed = compact(page_texts(second)[1])
    assert "FiO2(%):[30%-60%]40%" in detailed and "HFNC|Flow:16|FiO2:60%" in detailed
    assert changed["noninvasive"] == original["noninvasive"]
    assert cache.stats["builds"] == 2
    assert original == before and changed == changed_before


def test_prepared_packet_counts_cover_pages_without_changing_patient_targets(app, monkeypatch):
    from test_print_feedback import seed

    ss, sheets, statuses, signature, _ = seed(app, monkeypatch)
    original = deepcopy(ss["vault"])
    with display_clock(NOW):
        app.prepare_print_packet(sheets, None, target_pages=1, save_statuses=statuses, signature=signature)
        packet = app.handoff_download(sheets, None, include_safety_cover=True)()
    prepared = ss[PREPARATION_KEY]
    assert prepared["count"] == 2
    assert prepared["cover_pages"] == 1
    assert prepared["pages"] == len(page_texts(packet)) == 3
    assert prepared["overflow"] == 0
    assert ss["vault"] == original


def test_print_all_with_one_selected_room_still_includes_cover_and_excludes_other_rooms(app, monkeypatch):
    from test_direct_print_6137 import render
    from test_print_feedback import seed

    ss, _, _, _, _ = seed(app, monkeypatch)
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda store: None)
    render(app, monkeypatch)
    ss["print_rooms"] = ["P4104"]
    before = deepcopy(ss["vault"])
    downloads, errors = render(app, monkeypatch)
    assert not errors and len(downloads) == 1
    with display_clock(NOW):
        pages = page_texts(downloads[0][1]())
    assert len(pages) == 2 and TITLE in pages[0]
    assert re.findall(r"\bP410[24]\b", pages[0]) == ["P4104"]
    assert "P4102" not in "\n".join(pages)
    assert ss["vault"] == before
