from copy import deepcopy

import pytest

from face_page_respiratory import face_respiratory
from models import new_sheet, validate_sheet
from noninvasive import DEVICE_FIELDS, format_noninvasive, parse_respiratory, validate_noninvasive
from ventilation import VENTILATION_HISTORY_FALLBACK_NOTE
from vitals import parse_vitals


def source(*, mode=None, values=None, devices=None, vitals=None, warnings=None):
    result = new_sheet("R2001")
    if mode:
        result["ventilation"] = {"mode": mode, "values": values or {}}
    result["noninvasive"] = devices or []
    result["vitals"] = vitals or []
    result["import_warnings"] = warnings or {}
    return result


def device(name, **values):
    return {"device": name, "values": values, "flow_inferred": False, "pressure_inferred": False}


def vital(label, value, include=True):
    return {"label": label, "value": value, "section": "Respiratory", "include": include}


def parsed_source(c, d=None):
    parsed = parse_respiratory(c, d)
    assert not parsed.error
    result = source(devices=parsed.devices)
    result["ventilation"] = parsed.invasive
    validate_sheet(result)
    return result


@pytest.mark.parametrize("mode,expected", [
    ("Volume Targeted Pressure Control - PS", "PRVC"),
    ("Pressure Regulated Volume Control", "PRVC"),
    ("PRVC", "PRVC"),
    ("Pressure Control - Intermittent Mandatory Ventilation", "PC"),
    ("PCV", "PC"),
    ("HFOV", "HFOV"),
])
def test_supported_current_mode_is_compact_without_unrequested_settings(mode, expected):
    data = source(mode=mode, values={"PEEP (cm H2O)": "6", "PIP Set (cm H2O)": "22", "FiO2 (%)": "35 %"})
    before = deepcopy(data)
    assert face_respiratory(data) == {"respiratory_support": expected, "fio2": "35%"}
    assert data == before


def test_two_current_saved_supports_keep_their_own_settings():
    data = parsed_source(
        "Vent Mode: Bilevel Non Invasive Ventilation",
        "O2 Delivery Method: High Flow Nasal Cannula\nO2 Flow Rate (L/min): 10\nIPAP: 12\nEPAP: 6\nFiO2: 35",
    )
    before = deepcopy(data)
    assert face_respiratory(data) == {"respiratory_support": "BIPAP 12/6\nHFNC 10L", "fio2": "35%"}
    assert data == before


def test_accepted_pressure_and_flow_based_saved_entries_are_retained():
    data = source(devices=[device("BiPAP", IPAP="12", EPAP="6", FiO2="35"),
                           device("HFNC", Flow="10", FiO2="35")])
    data["noninvasive"][0]["pressure_inferred"] = True
    data["noninvasive"][1]["flow_inferred"] = True
    assert face_respiratory(data)["respiratory_support"] == "BIPAP 12/6\nHFNC 10L"


def test_explicit_invasive_and_noninvasive_snapshots_do_not_borrow_settings():
    data = source(mode="PC", values={"PEEP (cm H2O)": "8", "FiO2 (%)": "35"},
                  devices=[device("HFNC", Flow="10", FiO2="35")])
    validate_sheet(data)
    assert face_respiratory(data) == {"respiratory_support": "PC\nHFNC 10L", "fio2": "35%"}


def test_two_untimed_fio2_values_are_not_ordered_by_device_position():
    data = source(devices=[device("BiPAP", IPAP="12", EPAP="6", FiO2="40"),
                           device("HFNC", Flow="10", FiO2="30")])
    assert face_respiratory(data)["fio2"] == "?"
    data["noninvasive"].reverse()
    assert face_respiratory(data)["fio2"] == "?"


def test_missing_second_device_fio2_does_not_hide_the_only_reported_value():
    data = source(devices=[device("BiPAP", IPAP="12", EPAP="6", FiO2="40"), device("HFNC", Flow="10")])
    assert face_respiratory(data)["fio2"] == "40%"


def test_explicit_latest_fio2_wins_over_untimed_support_and_range():
    data = source(mode="PRVC", values={"FiO2 (%)": "35"},
                  vitals=[vital("FiO2 (%)", "20% to 40%"), vital("Last FiO₂", "FiO2 (%): 32 %")])
    assert face_respiratory(data) == {"respiratory_support": "PRVC", "fio2": "32%"}


def test_ordinary_fio2_cannot_be_assumed_newer_than_a_different_support_value():
    data = source(mode="PRVC", values={"FiO2 (%)": "35"}, vitals=[vital("FiO2", "40%")])
    assert face_respiratory(data)["fio2"] == "?"


def test_conflicting_latest_observations_stay_unknown_and_exclusions_are_respected():
    data = source(vitals=[vital("Last FiO2", "35%"), vital("Latest FiO2", "40%")])
    assert face_respiratory(data)["fio2"] == "?"
    data["vitals"][1]["include"] = False
    assert face_respiratory(data)["fio2"] == "35%"


def test_spo2_and_oxygen_flow_are_not_fio2():
    data = source(vitals=[vital("SpO2", "98%"), vital("O2 Flow Rate (L/min)", "10")])
    assert face_respiratory(data) == {"respiratory_support": "-", "fio2": "-"}


@pytest.mark.parametrize("warning", ["c", "d", "cd"])
def test_failed_support_source_does_not_reuse_old_settings(warning):
    data = source(mode="NAVA", values={"NAVA level": "1.5", "PEEP (cm H2O)": "6", "FiO2 (%)": "35"},
                  warnings={warning: [{"action": "not_updated"}]})
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "?"}
    data["vitals"] = [vital("Last FiO2", "42%")]
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "42%"}


def test_failed_e_source_does_not_revive_a_retained_latest_fio2():
    data = source(mode="PRVC", values={"FiO2 (%)": "35"}, vitals=[vital("Last FiO2", "70%")],
                  warnings={"e": [{"action": "not_updated"}]})
    assert face_respiratory(data) == {"respiratory_support": "PRVC", "fio2": "?"}


def history(snapshot, *, confirmed=True, notes=None, reported_at="2026-12-07T10:00"):
    snapshot["mode_history"] = {"reported_at": reported_at, "latest_confirmed": confirmed,
                                "notes": notes or [], "other_modes": [
        {"mode": "PS-CPAP", "values": {"PEEP (cm H2O)": "9", "Pressure Support (cm H2O)": "15", "FiO2 (%)": "80"},
         "reported_at": "2026-12-07T09:00", "include": True}]}


def test_old_included_trial_is_not_a_second_current_mode_or_fio2_source():
    data = source(mode="PRVC", values={"FiO2 set (%)": "40", "FiO2 (%)": "35"})
    history(data["ventilation"])
    before = deepcopy(data)
    assert face_respiratory(data) == {"respiratory_support": "PRVC", "fio2": "40%"}
    assert data == before


def test_unconfirmed_imported_primary_is_not_promoted_to_current():
    data = source(mode="PRVC", values={"FiO2 (%)": "35"})
    history(data["ventilation"], confirmed=False, notes=[VENTILATION_HISTORY_FALLBACK_NOTE], reported_at="")
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "?"}


def test_explicit_current_mode_edit_is_retained_without_copying_other_modes():
    data = source(mode="PC", values={"FiO2 (%)": "35"})
    history(data["ventilation"], confirmed=False, reported_at="", notes=[
        "The first mode was edited after import. Verify the displayed order against the current settings."])
    assert face_respiratory(data) == {"respiratory_support": "PC", "fio2": "35%"}


def test_unknown_current_mode_does_not_borrow_the_prior_recognized_mode():
    data = source(mode="Unrecognized current mode")
    history(data["ventilation"])
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "?"}


def test_explicit_source_mode_off_blocks_retained_invasive_snapshot():
    data = source(mode="PRVC", values={"FiO2 (%)": "35"})
    data["sbs_vent_mode"] = ""
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "?"}


def test_cpap_pressure_support_is_labeled_without_an_ipap_conversion():
    data = source(mode="PS-CPAP", values={"Pressure Support (cm H2O)": "8", "PEEP (cm H2O)": "6"})
    assert face_respiratory(data)["respiratory_support"] == "CPAP PS8/P6"


def test_zero_pressure_and_nava_level_are_preserved_but_zero_fio2_is_unknown():
    data = source(mode="NAVA", values={"NAVA level": "0", "PEEP (cm H2O)": "0", "FiO2 (%)": "0"})
    assert face_respiratory(data) == {"respiratory_support": "NAVA 0 P0", "fio2": "?"}
    assert face_respiratory(source(devices=[device("CPAP", EPAP="0")]))["respiratory_support"] == "CPAP 0"


def test_missing_fields_and_zero_flow_are_distinct():
    assert face_respiratory(source()) == {"respiratory_support": "-", "fio2": "-"}
    assert face_respiratory(source(devices=[device("HFNC")])) == {"respiratory_support": "HFNC -", "fio2": "-"}
    assert face_respiratory(source(devices=[device("HFNC", Flow="0")])) == {"respiratory_support": "?", "fio2": "?"}


def test_numeric_fields_keep_known_units_and_never_take_the_first_number_of_a_range():
    data = source(mode="NAVA", values={"NAVA level": "(S) 1.50 cm H2O/µV", "PEEP (cm H2O)": "6 cm H2O", "FiO2 (%)": "30 to 40 %"})
    assert face_respiratory(data) == {"respiratory_support": "NAVA 1.5 P6", "fio2": "?"}
    data["ventilation"]["values"]["NAVA level"] = "1.5 to 2.5"
    assert face_respiratory(data)["respiratory_support"] == "NAVA ? P6"


def test_pressure_typography_accepts_h20_but_not_h0o():
    data = source(devices=[device("BiPAP", IPAP="12 cm H20", EPAP="6 cm H₂O")])
    assert face_respiratory(data)["respiratory_support"] == "BIPAP 12/6"
    data["noninvasive"][0]["values"]["EPAP"] = "6 cm H0O"
    assert face_respiratory(data)["respiratory_support"] == "BIPAP 12/?"


def test_legacy_nava_niv_epap_does_not_become_peep_or_borrow_gain():
    data = source(devices=[device("NAVA NIV", EPAP="6", FiO2="30")])
    assert face_respiratory(data) == {"respiratory_support": "NAVA - E6", "fio2": "30%"}


def test_generic_nava_niv_import_retains_gain_and_explicit_peep_roundtrip():
    data = parsed_source("Vent Mode: NAVA NIV\nNAVA level: 1.5\nPEEP (cm H2O): 6\nFiO2 (%): 30")
    values = data["noninvasive"][0]["values"]
    assert values == {"NAVA level": "1.5", "PEEP": "6", "FiO2": "30"}
    validate_noninvasive(deepcopy(data["noninvasive"]))
    assert "NAVA level: 1.5" in format_noninvasive(data["noninvasive"])
    assert "PEEP: 6" in format_noninvasive(data["noninvasive"])
    assert "NAVA level" in DEVICE_FIELDS["NAVA NIV"] and "PEEP" in DEVICE_FIELDS["NAVA NIV"]
    assert face_respiratory(data) == {"respiratory_support": "NAVA 1.5 P6", "fio2": "30%"}


def test_dedicated_nava_niv_snapshot_replaces_generic_values_as_a_group():
    data = parsed_source("Vent Mode: NAVA NIV\nNAVA level: 9\nPEEP (cm H2O): 10\nFiO2 (%): 90\n"
                         "NAVA Ventilator Settings:\nNAVA level: 1.5\nPEEP (cm H2O): 6\nFiO2 (%): 30")
    assert face_respiratory(data) == {"respiratory_support": "NAVA 1.5 P6", "fio2": "30%"}


def test_timestamped_nava_niv_current_mode_keeps_its_dedicated_values():
    data = parsed_source("Vent Mode: NAVA NIV\nPEEP (cm H2O): 9\nFiO2 (%): 30\n"
                         "NAVA Ventilator Settings:\nNAVA level: 2\nPEEP (cm H2O): 6\nFiO2 (%): 40\n"
                         "All Vent Modes:\nVent Mode: NAVA NIV (12/07/2026 0800)")
    assert face_respiratory(data) == {"respiratory_support": "NAVA 2 P6", "fio2": "40%"}


@pytest.mark.parametrize("history_rows", [
    "Vent Mode: Unrecognized current mode (12/07/2026 1100)\nVent Mode: NAVA NIV (12/07/2026 0800)",
    "Vent Mode: NAVA NIV",
    "Vent Mode: NAVA NIV (12/07/2026 1100)\nVent Mode: CPAP NIV (12/07/2026 1100)",
])
def test_unconfirmed_niv_mode_history_does_not_save_a_historical_current_entry(history_rows):
    parsed = parse_respiratory("Vent Mode: NAVA NIV\nNAVA level: 2\nPEEP (cm H2O): 6\nFiO2 (%): 40\n"
                               "All Vent Modes:\n" + history_rows, None)
    assert parsed.error == "The latest non-invasive ventilator mode cannot be confirmed from the supplied mode history. Verify the current mode and its settings before importing."
    assert parsed.invasive is None and not parsed.devices


def test_confirmed_newer_niv_mode_keeps_its_own_settings_after_an_invasive_mode():
    data = parsed_source("Vent Mode: PC\nPEEP (cm H2O): 9\nFiO2 (%): 30\n"
                         "NAVA Ventilator Settings:\nNAVA level: 2\nPEEP (cm H2O): 6\nFiO2 (%): 40\n"
                         "All Vent Modes:\nVent Mode: NAVA NIV (12/07/2026 1100)\nVent Mode: PC (12/07/2026 0800)")
    assert face_respiratory(data) == {"respiratory_support": "NAVA 2 P6", "fio2": "40%"}


def test_unconfirmed_niv_history_keeps_existing_labeled_invasive_fallback_behavior():
    parsed = parse_respiratory("Vent Mode: PC\nPEEP (cm H2O): 9\nFiO2 (%): 30\n"
                              "All Vent Modes:\nVent Mode: NAVA NIV\nVent Mode: PC", None)
    # A previous invasive-only recovery remains durably unconfirmed and the
    # face page does not label it as the current support or latest FiO2.
    assert not parsed.error and parsed.invasive is not None
    data = source()
    data["ventilation"] = parsed.invasive
    data["noninvasive"] = parsed.devices
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "?"}


def test_blank_dedicated_nava_niv_fields_do_not_fall_back_to_generic_values():
    data = parsed_source("Vent Mode: NAVA NIV\nNAVA level: 9\nPEEP (cm H2O): 10\nFiO2 (%): 90\n"
                         "NAVA Ventilator Settings:\nNAVA level:\nPEEP (cm H2O):\nFiO2 (%):")
    assert data["noninvasive"][0]["values"] == {}
    assert face_respiratory(data) == {"respiratory_support": "NAVA - P-", "fio2": "-"}


@pytest.mark.parametrize("mode,expected", [("PRVC", "PRVC"), ("PC", "PC"), ("CPAP NIV", "CPAP 5")])
def test_dedicated_nava_settings_never_leak_into_other_modes(mode, expected):
    data = parsed_source("Vent Mode: " + mode + "\nPEEP (cm H2O): 5\nFiO2 (%): 35\n"
                         "NAVA Ventilator Settings:\nNAVA level: 1.5\nPEEP (cm H2O): 9\nFiO2 (%): 80")
    assert face_respiratory(data) == {"respiratory_support": expected, "fio2": "35%"}


def test_conflicting_explicit_nava_niv_peep_and_epap_are_rejected():
    parsed = parse_respiratory("Vent Mode: NAVA NIV\nNAVA level: 1.5\nPEEP (cm H2O): 6", "EPAP: 5")
    assert parsed.error and "PEEP" in parsed.error and "EPAP" in parsed.error
    assert not parsed.devices
    equal = parsed_source("Vent Mode: NAVA NIV\nNAVA level: 1.5\nPEEP (cm H2O): 6", "EPAP: 6")
    assert equal["noninvasive"][0]["values"]["EPAP"] == "6"
    assert equal["noninvasive"][0]["values"]["PEEP"] == "6"
    assert face_respiratory(equal)["respiratory_support"] == "NAVA 1.5 P6"


@pytest.mark.parametrize("field", ["NAVA level", "PEEP"])
def test_new_nava_niv_editor_fields_validate_without_changing_legacy_shape(field):
    legacy = [device("NAVA NIV", EPAP="6")]
    validate_noninvasive(legacy)
    changed = deepcopy(legacy)
    changed[0]["values"][field] = "0"
    validate_noninvasive(changed)
    changed[0]["values"][field] = "-1"
    with pytest.raises(ValueError):
        validate_noninvasive(changed)


def epic_fio2_source(value, *, label="FiO2 (%)", support=True):
    result = new_sheet("R9001")
    if support:
        parsed = parse_respiratory(None,
            "O2 Delivery Method: High Flow Nasal Cannula\nO2 Flow Rate (L/min): 16 L/min\nFiO2: 60 %")
        assert not parsed.error
        result["ventilation"], result["noninvasive"] = parsed.invasive, parsed.devices
    observed = parse_vitals(label + ": " + value)
    assert not observed.error
    result["vitals"] = observed.rows
    validate_sheet(result)
    return result


def test_epic_screenshot_fio2_format_uses_recorded_last_value_without_source_changes():
    data = epic_fio2_source("[60 %] 60 %")
    before = deepcopy(data)
    assert face_respiratory(data) == {"respiratory_support": "HFNC 16L", "fio2": "60%"}
    assert data["vitals"][0]["value"] == "[60 %] 60 %"
    assert data == before


@pytest.mark.parametrize("label", ["FiO2", "FiO2 (%)", "FiO₂ (%)"])
def test_epic_range_and_last_scalar_override_untimed_device_fio2(label):
    data = epic_fio2_source("[30 %-60 %] 40 %", label=label)
    assert face_respiratory(data) == {"respiratory_support": "HFNC 16L", "fio2": "40%"}


@pytest.mark.parametrize("value,expected", [
    ("[30 %-60 %] 70 %", "70%"),
    ("[60 %] 40 %", "40%"),
    ("[0 %-60 %] 40 %", "40%"),
    ("[30 %-60 %] 30 %", "30%"),
    ("[30 %-60 %] 60 %", "60%"),
    ("[30.0 %-60.00 %] 40.50 %", "40.5%"),
])
def test_historical_fio2_bounds_do_not_supply_or_constrain_the_latest_scalar(value, expected):
    assert face_respiratory(epic_fio2_source(value))["fio2"] == expected


@pytest.mark.parametrize("value", ["[30 %-60 %]", "[60 %]", "[0 %-60 %]"])
def test_epic_range_only_does_not_poison_an_independent_value_or_invent_one(value):
    assert face_respiratory(epic_fio2_source(value))["fio2"] == "60%"
    assert face_respiratory(epic_fio2_source(value, support=False))["fio2"] == "-"


@pytest.mark.parametrize("value", [
    "[30 %-60 %] 0 %", "[30 %-60 %] 101 %", "[30 %-60 %] pending",
    "[30 %-60 %] 40 % 50 %", "[30 %-60 %] Avg: 40 %", "[30 %-60 %] 40",
    "[60 %-30 %] 40 %", "[30-60] 40 %", "[30 %-60 % 40 %", "[30 %-101 %] 40 %",
])
def test_malformed_or_unusable_explicit_epic_last_fio2_stays_unknown(value):
    assert face_respiratory(epic_fio2_source(value))["fio2"] == "?"


def test_epic_last_scalar_participates_in_conflicting_explicit_latest_detection():
    data = epic_fio2_source("[30 %-60 %] 40 %")
    data["vitals"].extend(parse_vitals("Last FiO2: 50 %").rows)
    assert face_respiratory(data)["fio2"] == "?"
    data["vitals"][1]["value"] = "40 %"
    assert face_respiratory(data)["fio2"] == "40%"


def test_epic_latest_source_obeys_exclusion_and_failed_e_provenance():
    data = epic_fio2_source("[30 %-60 %] 40 %")
    data["vitals"][0]["include"] = False
    assert face_respiratory(data)["fio2"] == "60%"
    data["vitals"][0]["include"] = True
    data["import_warnings"] = {"e": [{"action": "not_updated"}]}
    assert face_respiratory(data)["fio2"] == "?"


def test_epic_latest_observation_remains_independent_of_failed_support_source():
    data = epic_fio2_source("[30 %-60 %] 40 %")
    data["import_warnings"] = {"cd": [{"action": "not_updated"}]}
    assert face_respiratory(data) == {"respiratory_support": "?", "fio2": "40%"}


def test_range_under_an_explicit_latest_label_is_not_a_scalar():
    assert face_respiratory(epic_fio2_source("[30 %-60 %]", label="Last FiO2"))["fio2"] == "?"
