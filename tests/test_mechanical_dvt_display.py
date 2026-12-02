"""Synthetic AH mechanical prophylaxis integration and print checks."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO

import pytest
from pypdf import PdfReader

from active_orders import active_orders_text, mechanical_prophylaxis_text
from batching import available_handoffs
from capd_audit import audit_snapshot
from categories import apply_category_rules, save_category
from empty_groups import refresh_empty_group_layout
from exports import handoff_html, handoff_pdf, handoff_text
from import_review import diagnostic
from importing import import_replacement, import_sections
from lab_windows import EASTERN, display_clock
from labs import parse_labs
from models import fields_with_medications, new_sheet, new_vault, save_sheet_in
from pdf_cache import SessionPdfCache, cached_handoffs_pdf
from security import generate_key, open_vault, seal_vault
from test_rooms_infusions import med


NOW = datetime(2026, 12, 1, 16, 30, tzinfo=EASTERN)
SCD = "Apply sequential compression device"
TEDS = "Apply TED stockings"
CAPD = "Cornell Assessment of Pediatric Delirium"


def source(*names):
    entries = "".join("\t" + name + "\n\t\tFrequency: Until discontinued\n"
                      "\t\tNumber of Occurrences: Until Specified\n" for name in names)
    return "ah" * 12 + "\nActive Orders\nNursing\n" + entries + "ah" * 12


def sheet(*names):
    result = import_replacement("P4102", source(*names), new_vault()["settings"])
    assert result.sheet is not None and not result.errors
    return result.sheet


def pdf_text(data):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)


@pytest.mark.parametrize("orders,label", [((SCD,), "SCD"), ((TEDS,), "TEDS"), ((SCD,TEDS), "SCD/TEDS")])
@pytest.mark.parametrize("renderer", [handoff_text, handoff_html, handoff_pdf])
def test_devices_print_once_below_dvt_in_every_output(orders,label,renderer):
    patient = sheet(*orders)
    before = deepcopy(patient)
    result = renderer(patient,NOW)
    text = pdf_text(result) if isinstance(result,bytes) else result
    assert text.count("DVT Prophylaxis") == 1
    assert text.count(label) == 1
    assert text.index("DVT Prophylaxis") < text.index(label)
    assert "DVT Prophylaxis: None" not in text
    assert "<b>DVT Prophylaxis:</b> None" not in text
    assert active_orders_text(patient["active_orders"]) == ""
    assert patient == before


def test_mechanical_and_medication_prophylaxis_share_one_group():
    patient = sheet(SCD,TEDS)
    patient["medications"] = [med("enoxaparin SYNTHETIC_MEDICATION",dose="1 mg",route="Subcutaneous",
                                  frequency="q12h",rate="",section="Hematology")]
    heme = fields_with_medications(patient)["Hematology"]
    assert heme.count("DVT Prophylaxis") == 1
    assert "None" not in heme
    assert "enoxaparin SYNTHETIC_MEDICATION" in heme and "SCD/TEDS" in heme


def test_duplicate_compression_orders_do_not_repeat_display():
    patient = sheet(SCD,TEDS,SCD,TEDS)
    heme = fields_with_medications(patient)["Hematology"]
    assert heme == "DVT Prophylaxis\nSCD/TEDS"


def test_new_order_snapshot_removes_previously_listed_device():
    patient = sheet(SCD,TEDS)
    result = import_sections(patient,source(TEDS),new_vault()["settings"])
    assert not result.errors
    assert fields_with_medications(result.sheet)["Hematology"] == "DVT Prophylaxis\nTEDS"
    result = import_sections(result.sheet,source(),new_vault()["settings"])
    assert not result.errors
    assert "SCD" not in fields_with_medications(result.sheet)["Hematology"]
    assert "TEDS" not in fields_with_medications(result.sheet)["Hematology"]


def test_failed_ah_and_missing_replacement_cannot_retain_device():
    patient = sheet(SCD,TEDS)
    invalid = source(SCD).rsplit("ah"*12,1)[0]
    rejected = import_sections(patient,invalid,new_vault()["settings"])
    assert mechanical_prophylaxis_text(rejected.sheet) == ""
    heme = fields_with_medications(rejected.sheet)["Hematology"]
    assert "SCD" not in heme and "TEDS" not in heme
    replaced = import_replacement("P4102","aaaaaaaa\nDiagnoses:\nSYNTHETIC NEW\naaaaaaaa",new_vault()["settings"])
    assert mechanical_prophylaxis_text(replaced.sheet) == ""


def test_ah_warning_hides_device_but_preserves_medication_prophylaxis():
    patient = sheet(SCD)
    patient["medications"] = [med("enoxaparin SYNTHETIC_MEDICATION",dose="1 mg",route="Subcutaneous",
                                  frequency="q12h",rate="",section="Hematology")]
    patient["import_warnings"]["ah"] = [diagnostic("ah","section_boundary",action="active_orders_hidden")]
    heme = fields_with_medications(patient)["Hematology"]
    assert "SCD" not in heme and "SYNTHETIC_MEDICATION" in heme


def test_mechanical_only_import_is_a_printable_handoff():
    patient = sheet(SCD)
    assert list(available_handoffs(new_vault(),{patient["room"]:patient})) == ["P4102"]


def test_old_and_new_order_snapshots_roundtrip_without_filling_old_devices():
    current = sheet(SCD,TEDS)
    old = new_sheet("P4104")
    old["active_orders"] = {"schema":1,"rows":[],"capd_ordered":False}
    vault = save_sheet_in(save_sheet_in(new_vault(),current),old)
    key = generate_key()
    restored = open_vault(seal_vault(vault,key),key)
    assert restored == vault
    assert mechanical_prophylaxis_text(restored["rooms"]["P4104"]) == ""
    assert mechanical_prophylaxis_text(restored["rooms"]["P4102"]) == "SCD/TEDS"


@pytest.mark.parametrize("has_medication",[False,True])
def test_renamed_nested_dvt_group_keeps_device_and_antixa_together(has_medication):
    settings = save_category(new_vault()["settings"],"Anticoagulation","Hematology",ident="custom:anticoag")
    settings = save_category(settings,"DVT prevention","Hematology",ident="group:dvt",parent="custom:anticoag")
    patient = sheet(SCD,TEDS)
    if has_medication:
        patient["medications"] = apply_category_rules([med("enoxaparin SYNTHETIC_MEDICATION",dose="1 mg",route="Subcutaneous",frequency="q12h",rate="",section="Hematology")],settings)
    patient["labs"] = parse_labs("LABS:\nComponent\tValue\tDate\nHEPLMW\t0.50\t12/01/2026").data
    refresh_empty_group_layout(patient,settings)
    with display_clock(NOW):
        heme = fields_with_medications(patient)["Hematology"]
    assert heme.index("Anticoagulation") < heme.index("DVT prevention") < heme.index("SCD/TEDS")
    assert "Anti-Xa" in heme
    assert "None" not in heme and heme.count("SCD/TEDS") == 1


def test_updated_device_combination_rebuilds_pdf_cache():
    patient = sheet(SCD)
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([patient],cache,NOW)
    refreshed = import_sections(patient,source(SCD,TEDS),new_vault()["settings"]).sheet
    second = cached_handoffs_pdf([refreshed],cache,NOW)
    assert cache.stats["builds"] == 2
    assert "SCD/TEDS" not in pdf_text(first) and "SCD/TEDS" in pdf_text(second)


def test_compression_orders_leave_capd_audit_counts_unchanged():
    without = audit_snapshot([sheet(CAPD)],NOW)
    with_devices = audit_snapshot([sheet(SCD,TEDS,CAPD)],NOW)
    assert with_devices == without
