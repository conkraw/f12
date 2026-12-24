"""Review marks on the current active schedule and handoff. Synthetic data only."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO

import pytest
from pypdf import PdfReader

from active_orders import lab_schedule_text, respiratory_imaging_text
from exports import handoff_html, handoff_pdf, handoffs_pdf, handoff_text, pdf_content_signature
from import_review import diagnostic
from importing import import_replacement
from lab_windows import display_clock
from models import fields_with_medications, new_vault
from test_callbacks import app, open_room
from test_ui_smoke import equip

NOW = datetime(2026, 1, 3, 17, tzinfo=timezone.utc)
STAMP = "01/02/2026"
CORE = {"ALT": "19", "AST": "25", "ALKPHOS": "131", "BILITOT": "0.4", "ALBUMIN": "4.2"}


def order(name, frequency="Daily", duration="Until Specified"):
    return (f"\t{name}\n\t\tFrequency: {frequency}\n"
            f"\t\tNumber of Occurrences: {duration}\n")


def lab(name, value, date=STAMP):
    return f"{name}\t{value}\t{date}\n"


def panel(values=CORE, date=STAMP):
    return "".join(lab(key, value, date) for key, value in values.items())


def imported(orders, labs="", meds="", imaging=""):
    source = "ahahahah\nActive IP Orders\nLab\n" + orders
    if imaging:
        source += "Imaging\n" + imaging
    source += "ahahahah\n"
    if labs:
        source += "gggggggg\nLabs:\nComponent\tValue\tDate\n" + labs + "gggggggg\n"
    if meds:
        source += "bbbbbbbb\nMedications:\n" + meds + "bbbbbbbb\n"
    result = import_replacement("P4102", source, new_vault()["settings"])
    assert not result.errors and not result.sheet["import_warnings"]
    return result.sheet


def schedule(sheet):
    return lab_schedule_text(sheet["active_orders"], sheet=sheet)


@pytest.fixture(autouse=True)
def fixed_time():
    with display_clock(NOW):
        yield


@pytest.mark.parametrize("frequency,flag", [
    ("q12h", True), ("Q12", True), ("Every 12 hours", True), ("Q 12 hrs", True),
    ("q720min", True), ("Q6", False), ("Daily", False), ("BID", False),
    ("q12h prn", False), ("q0h", False), ("Q120", False), ("q12 days", False),
])
def test_exact_bmp_interval(frequency, flag):
    text = schedule(imported(order("Basic Metabolic Panel", frequency)))
    assert text.startswith("*BMP") is flag
    assert "de-escalation" not in text.lower()


@pytest.mark.parametrize("frequency,flag", [
    ("Daily", True), ("q12h", True), ("Q4", True), ("q24h", True), ("Every 1 day", True),
    ("Daily AM", True), ("BID", True), ("TID", True), ("QID", True), ("qAM", True),
    ("Every 30 minutes", True), ("QOD", False), ("q48h", False), ("q25h", False),
    ("q Mon", False), ("weekly", False), ("AM draw", False), ("q6h PRN", False),
])
def test_coag_frequency(frequency, flag):
    text = schedule(imported(order("Protime-INR", frequency), lab("INR", "1.2")))
    assert text.startswith("*PT/INR ") is flag


@pytest.mark.parametrize("value,flag", [
    ("1.29", True), ("1.1 (H)", True), ("<1.3", True), ("<=1.29", True),
    ("1.3", False), ("1.30", False), ("1.31", False), ("<=1.3", False),
    (">1.1", False), ("0", False), ("pending", False), ("1.2 seconds", False),
    ("1.1 corrected", False), ("1.1-1.5", False), ("1.2 ratio", True),
])
def test_strict_latest_inr(value, flag):
    labs = lab("INR", "1.0", "01/01/2026") + lab("INR", value)
    assert schedule(imported(order("Coags"), labs)).startswith("*Coags ") is flag


@pytest.mark.parametrize("name", [
    "INR", "Prothrombin time", "Protime-INR", "PT", "PT/INR", "PT and PTT",
    "PT/INR, PTT", "PT/PTT/INR", "Coagulation panel", "Coagulation profile",
])
def test_coag_aliases(name):
    assert schedule(imported(order(name), lab("INR", "1.0"))).startswith("*")


@pytest.mark.parametrize("name", [
    "APTT", "PTT", "Fibrinogen", "Anti-Xa", "D-dimer", "PT mixing study",
    "Magnesium", "Phosphorus", "CBC interpretation", "Bilirubin", "AST", "CMP reflex",
])
def test_unrelated_order(name):
    assert "*" not in schedule(imported(order(name, "Q12"), panel() + lab("INR", "1.0")))


@pytest.mark.parametrize("name", [
    "Comprehensive Metabolic Panel", "CMP", "Hepatic Function Tests", "Liver Function Tests",
    "Hepatic Panel", "Hepatic Function Panel (HMC ONLY)", "Liver Function Panel",
    "Liver panel", "LFT", "LFTs", "HFTs",
])
def test_liver_aliases(name):
    assert schedule(imported(order(name), panel())).startswith("*")


@pytest.mark.parametrize("key", [*CORE, "BILIDIR", "TOTAL PROTEIN", "GGT"])
@pytest.mark.parametrize("bad", ["30 (H)", "4 (L)", "1.9*", "Pending", "<2"])
def test_flags_and_uninterpretable_results(key, bad):
    labs = panel({**CORE, key: bad})
    assert "*" not in schedule(imported(order("CMP") + order("LFTs"), labs))


@pytest.mark.parametrize("key", CORE)
def test_liver_panel_must_be_complete(key):
    values = dict(CORE)
    values.pop(key)
    assert "*" not in schedule(imported(order("Liver Panel"), panel(values)))


def test_latest_panel_without_backfilling_or_reordering_ambiguous_collections():
    old = panel(date="01/01/2026")
    new = panel(date=STAMP + " 09:00")
    older_high = lab("AST", "67 (H)", STAMP + " 07:00")
    assert "*" in schedule(imported(order("CMP"), new + older_high + old))
    for labs in (old + lab("AST", "20"), old + new + lab("ALT", "20", STAMP + " 10:00"),
                 panel() + lab("ALT", "70 (H)"), new + lab("ALT", "70 (H)")):
        assert "*" not in schedule(imported(order("CMP"), labs))
    sheet = imported(order("CMP"), old + new)
    sheet["labs"]["rows"][-1]["include"] = False
    assert "*" not in schedule(sheet)


def test_inr_time_conflicts_hidden_and_missing_results():
    order_text = order("PT/INR", "q6h")
    for labs in ("", lab("PT", "1.1"), lab("INR", "1.1") + lab("INR", "1.6"),
                 lab("INR", "1.0", "01/04/2026"), lab("INR", "1.0", "01/03/2026 18:00")):
        assert "*" not in schedule(imported(order_text, labs))
    old, new = lab("INR", "1.0", STAMP + " 08:00"), lab("INR", "1.2", STAMP + " 09:00")
    sheet = imported(order_text, new + old)
    assert "*" in schedule(sheet)
    sheet["labs"]["rows"][0]["include"] = False
    assert "*" not in schedule(sheet)
    sheet["labs"]["rows"][0]["include"] = True
    sheet["admission_date"] = "01/03/2026"
    assert "*" not in schedule(sheet)


@pytest.mark.parametrize("name", ["CBC", "CBC and differential", "CBC auto differential",
    "Complete blood count", "CBC w/diff", "CBC without differential", "CBC with manual diff"])
def test_cbc_requires_no_active_infusion(name):
    line = "• heparin PF infusion 100 unit/mL\t15 Units/kg/hr\tIntravenous\tContinuous\t\t0.68 mL/hr\t\n"
    orders = order(name, "q48h")
    assert "*" in schedule(imported(orders))
    assert "*" not in schedule(imported(orders, meds=line))
    assert "*" in schedule(imported(orders, meds=line.replace("• ", "• [Held by provider] ")))
    assert "*" in schedule(imported(orders, meds="• heparin flush\t10 Units\tIntracatheter\tq24h\t\t\t\n"))


@pytest.mark.parametrize("frequency,duration", [
    ("Once", "1 Occurrence"), ("q12h", "1 Occurrence"), ("PRN", "Until Specified"),
    ("STAT", "1 Day"), ("q12h PRN", "Until Discontinued"), ("Unknown", "2 Days"),
])
def test_only_scheduled_repeated_tests(frequency, duration):
    orders = "".join(order(name, frequency, duration) for name in ("CBC", "CMP", "BMP", "PT/INR"))
    assert "*" not in schedule(imported(orders, panel() + lab("INR", "1.0")))


def test_failed_sections_do_not_use_stale_data():
    sheet = imported(order("CBC") + order("CMP") + order("PT") + order("BMP", "Q12"),
                     panel() + lab("INR", "1.0"))
    for key in ("b", "g"):
        sheet["import_warnings"][key] = [diagnostic(key, "section_parse_failed")]
    assert schedule(sheet) == "CBC QD, *BMP Q12, CMP QD, PT QD"
    sheet["import_warnings"]["ah"] = [diagnostic("ah", "section_parse_failed")]
    assert fields_with_medications(sheet)["Lab Schedule"] == "Active orders not imported. Review needed."


def test_lab_schedule_editor_and_all_outputs_agree(app, monkeypatch):
    orders = (order("Protime-INR") + order("Magnesium", "Q12h") + order("CBC") * 2
              + order("BMP", "q12h", "3 Days") + order("CMP"))
    sheet = imported(orders, panel() + lab("INR", "1.21"), imaging=order("XR Chest portable"))
    before = deepcopy(sheet)
    plain = "CBC QD, BMP Q12 x 3 days, CMP QD, Mg Q12, PT/INR QD"
    marked = "*CBC QD, *BMP Q12 x 3 days, *CMP QD, Mg Q12, *PT/INR QD"
    assert lab_schedule_text(sheet["active_orders"]) == plain
    assert respiratory_imaging_text(sheet) == "CXR QD"
    assert fields_with_medications(sheet)["Lab Schedule"] == marked
    open_room(app)
    app.set_editor("P4102", sheet)
    equip(app, monkeypatch)
    shown = []
    app.st.text = shown.append
    app.active_orders_editor(app.st.session_state["drafts"]["P4102"])
    assert shown == [marked]
    for text in (handoff_text(sheet, NOW), handoff_html(sheet, NOW)):
        assert marked in text and "de-escalation" not in text.lower()
    assert "<strong>Lab Schedule:</strong>" in handoff_html(sheet, NOW)
    for data in (handoff_pdf(sheet, NOW), handoffs_pdf([sheet], NOW)):
        text = " ".join(" ".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages).split())
        assert marked in text and "de-escalation" not in text.lower()
        assert "Lab Schedule: " + marked in text
    assert sheet == before


def test_render_time_refresh_and_cache():
    time1 = datetime(2026, 1, 3, 12, tzinfo=timezone.utc)
    sheet = imported(order("INR"), lab("INR", "1.1", "01/03/2026 09:00"))
    assert "*INR QD" not in handoff_text(sheet, time1)
    assert "*INR QD" in handoff_text(sheet, NOW)
    assert pdf_content_signature(sheet, time1) != pdf_content_signature(sheet, NOW)


def test_weekday_order_and_reversed_coag_panel():
    orders = (order("CBC", "Q Mon/Wed/Fri") + order("LFTs", "q Mon")
              + order("aPTT and PT/INR", "Q8h") + order("Coags", "Q Mon/Wed/Fri"))
    text = schedule(imported(orders, panel() + lab("INR", "1.1")))
    assert "*CBC Mon/Wed/Fri" in text and "*LFTs Mon" in text
    assert "*aPTT and PT/INR Q8" in text and "*Coags" not in text
