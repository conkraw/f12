"""Synthetic room-entry, archive and active-session checks for PICU Handoff."""
from copy import deepcopy

import pytest

from models import (ValidationError, new_sheet, new_vault, normalize_room_entry,
                    save_sheet_in, upgrade_vault, validate_vault)
from security import generate_key, open_vault, seal_vault
from test_callbacks import app, open_room


def enter(app, label):
    ss = app.st.session_state
    ss.update(room_choice="Other room", other_room=label)
    app.open_room()
    return ss


def test_every_four_digit_room_and_matching_prefix():
    for n in range(1000, 10000):
        label = str(n)
        expected = "P" + label if label.startswith("4") else label
        assert normalize_room_entry(label) == expected
        assert normalize_room_entry("p" + label) == "P" + label
        assert normalize_room_entry(expected) == expected


@pytest.mark.parametrize("label, expected", [
    (" 4401 ", "P4401"), ("P4403", "P4403"), ("p4405", "P4405"),
    ("PP4407", "P4407"), ("OR", "OR"), ("er", "ER"), ("or4401", "OR4401"),
    ("ER 4401", "ER 4401"), ("OR-4", "OR-4"), ("4401-A", "4401-A"),
    ("440", "440"), ("44010", "44010"), ("3401", "3401"), ("0401", "0401"),
])
def test_other_room_opens_with_expected_key(app, label, expected):
    ss = enter(app, label)
    assert ss["current_room"] == ss["room_choice"] == expected
    assert set(ss["drafts"]) == set(ss["base_sheets"]) == {expected}
    assert ss["drafts"][expected]["room"] == expected


def test_unchanged_input_validation(app):
    for label in ("", " ", "4401!", "<4401>", "4" * 17):
        ss = enter(app, label)
        assert ss["notice"][0] == "error"
        assert not ss["drafts"]


def test_typing_each_form_reopens_the_same_handoff(app):
    ss = enter(app, "4401")
    original = ss["drafts"]["P4401"]
    original["fields"]["Tasks"] = "Synthetic pending task"
    app.save_room(None)
    for label in ("P4401", "4401", "p4401", "PP4401"):
        enter(app, "OR")
        enter(app, label)
        assert ss["drafts"]["P4401"]["id"] == original["id"]
        assert ss["drafts"]["P4401"]["fields"]["Tasks"] == "Synthetic pending task"
        assert "4401" not in ss["vault"]["rooms"] and "4401" not in ss["drafts"]


def test_configured_rooms_follow_the_same_rule(app):
    ss = app.st.session_state
    ss.update(admin_rooms="4401\nP4401\n4403\nER\nOR\n5309", admin_diagnosis_dest="Diagnoses")
    app.save_admin_settings(None)
    assert ss["vault"]["settings"]["rooms"] == ["P4401", "P4403", "ER", "OR", "5309"]


def old_vault():
    sheet = new_sheet("P4401")
    sheet["room"] = "4401"
    sheet["fields"]["Tasks"] = "Synthetic saved task"
    v = save_sheet_in(new_vault(), sheet)
    v["settings"]["rooms"] = ["4401", "P4401", "OR", "ER"]
    return v


def test_legacy_encrypted_handoff_preserves_id_and_contents(app):
    original = old_vault()
    before = deepcopy(original)
    key = generate_key()
    loaded = open_vault(seal_vault(original, key), key)
    assert original == before
    assert loaded["settings"]["rooms"] == ["P4401", "OR", "ER"]
    assert loaded["rooms"] == {"P4401": dict(original["rooms"]["4401"], room="P4401")}
    assert open_vault(seal_vault(loaded, key), key) == loaded
    app.st.session_state["vault"] = loaded
    ss = enter(app, "4401")
    assert ss["drafts"]["P4401"]["id"] == original["rooms"]["4401"]["id"]
    assert ss["drafts"]["P4401"]["fields"]["Tasks"] == "Synthetic saved task"


def test_live_session_preserves_pending_edits_and_saved_version(app):
    ss = app.st.session_state
    ss["vault"] = old_vault()
    ss.update(current_room="4401", room_choice="4401", print_rooms=["4401"],
              drafts=deepcopy(ss["vault"]["rooms"]), base_sheets=deepcopy(ss["vault"]["rooms"]))
    ss["drafts"]["4401"]["fields"]["Tasks"] = "Synthetic local edit"
    app.upgrade_existing_session()
    assert ss["current_room"] == ss["room_choice"] == "P4401"
    assert ss["print_rooms"] == ["P4401"]
    assert ss["drafts"]["P4401"]["fields"]["Tasks"] == "Synthetic local edit"
    assert ss["base_sheets"] == ss["vault"]["rooms"]
    assert ss["base_sheets"]["P4401"]["fields"]["Tasks"] == "Synthetic saved task"
    app.save_room(None)
    assert ss["vault"]["rooms"]["P4401"]["fields"]["Tasks"] == "Synthetic local edit"


def test_conflicting_saved_rooms_remain_separate(app):
    original = save_sheet_in(old_vault(), new_sheet("P4401"))
    loaded = upgrade_vault(deepcopy(original))
    assert loaded == original
    validate_vault(loaded)
    app.st.session_state["vault"] = loaded
    for label in ("4401", "P4401"):
        ss = enter(app, label)
        assert ss["notice"][0] == "error"
        assert "current_room" not in ss
    for label in ("4401", "P4401"):
        open_room(app, label)
        assert ss["current_room"] == label
        assert ss["drafts"][label]["id"] == original["rooms"][label]["id"]


def test_corrupt_key_is_still_rejected():
    v = old_vault()
    v["rooms"]["4401"]["room"] = "P4401"
    with pytest.raises(ValidationError):
        upgrade_vault(v)


@pytest.mark.parametrize("removed", ["P4401", "4401"])
def test_undo_restores_both_sides_of_an_old_pair(app, removed):
    original = save_sheet_in(old_vault(), new_sheet("P4401"))
    ss = app.st.session_state
    ss["vault"] = deepcopy(original)
    survivor = "4401" if removed == "P4401" else "P4401"
    open_room(app, survivor)
    ss["drafts"][survivor]["fields"]["Tasks"] = "Pending change"
    app.remove_custom_room(removed, None)
    app.upgrade_existing_session()
    assert ss["current_room"] == "P4401"
    assert list(ss["vault"]["rooms"]) == ["P4401"]
    assert ss["vault"]["rooms"]["P4401"]["id"] == original["rooms"][survivor]["id"]
    app.undo_room_removal(None)
    app.upgrade_existing_session()
    assert ss["vault"]["rooms"] == original["rooms"]
    assert ss["current_room"] == survivor
    assert ss["drafts"][survivor]["fields"]["Tasks"] == "Pending change"
    assert ss["base_sheets"][survivor] == original["rooms"][survivor]


def test_first_room_callback_after_update_keeps_the_existing_id(app):
    ss = app.st.session_state
    ss["vault"] = old_vault()
    original_id = ss["vault"]["rooms"]["4401"]["id"]
    enter(app, "P4401")
    assert ss["current_room"] == "P4401"
    assert ss["drafts"]["P4401"]["id"] == original_id
    assert set(ss["vault"]["rooms"]) == {"P4401"}


def test_saved_room_prefix_reaches_print_and_text_outputs(app):
    from io import BytesIO
    from pypdf import PdfReader
    from exports import handoff_html, handoff_pdf, handoff_text
    ss = enter(app, "4466")
    ss["paste"] = "aaaaaaaa\nDiagnoses:\n1. SYNTHETIC HANDOFF\naaaaaaaa"
    app.create_handoff()
    saved = ss["vault"]["rooms"]["P4466"]
    pdf = PdfReader(BytesIO(handoff_pdf(saved)))
    for output in (handoff_html(saved), handoff_text(saved), pdf.pages[0].extract_text()):
        assert "P4466" in output and "PP4466" not in output
