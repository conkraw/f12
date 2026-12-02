"""Mechanical DVT prophylaxis flags from synthetic active nursing orders."""
from copy import deepcopy

import pytest

from active_orders import (active_orders_text, capd_order_status,
                           mechanical_prophylaxis_text, parse_active_orders,
                           validate_active_orders)


def order(name, extra=""):
    return ("\t" + name + "\n\t\tFrequency: Until discontinued\n"
            "\t\tNumber of Occurrences: Until Specified\n" + extra)


def source(*names, category="Nursing"):
    return "Active Orders\n" + category + "\n" + "".join(order(name) for name in names)


def parsed(text):
    result = parse_active_orders(text)
    assert result.error == ""
    assert result.data is not None
    return result.data


@pytest.mark.parametrize("names,expected", [
    (("Apply sequential compression device",), "SCD"),
    (("Apply TED stockings",), "TEDS"),
    (("Apply sequential compression device", "Apply TED stockings"), "SCD/TEDS"),
    (("Apply TED stockings", "Apply sequential compression device"), "SCD/TEDS"),
])
def test_each_requested_combination_has_exact_shorthand(names, expected):
    data = parsed(source(*names))
    assert mechanical_prophylaxis_text({"active_orders": data}) == expected
    assert data["mechanical_prophylaxis"] == expected.split("/")
    assert data["rows"] == []
    assert data["capd_ordered"] is False
    assert active_orders_text(data) == ""


@pytest.mark.parametrize("name,expected", [
    ("Apply sequential compression devices", "SCD"),
    ("Sequential compression device", "SCD"),
    ("Apply sequential compression device Bilateral lower extremities", "SCD"),
    ("Apply sequential compression device (SCD)", "SCD"),
    ("APPLY   SEQUENTIAL COMPRESSION DEVICE", "SCD"),
    ("Apply SCD", "SCD"),
    ("Apply SCDs", "SCD"),
    ("TED stocking", "TEDS"),
    ("TED stockings", "TEDS"),
    ("TEDS stockings", "TEDS"),
    ("TED(S) stockings", "TEDS"),
    ("Apply TED stocking Bilateral", "TEDS"),
    ("Apply TED stockings, knee high", "TEDS"),
    ("Apply TED hose", "TEDS"),
    ("TED hose", "TEDS"),
    ("Apply T.E.D. stockings", "TEDS"),
])
def test_explicit_order_title_variants(name, expected):
    data = parsed(source(name))
    assert mechanical_prophylaxis_text({"active_orders": data}) == expected


def test_duplicate_orders_are_one_canonical_device_pair():
    data = parsed(source("Apply TED stockings", "Apply SCD", "Apply TED stockings",
                         "Apply sequential compression device"))
    assert data["mechanical_prophylaxis"] == ["SCD", "TEDS"]
    assert mechanical_prophylaxis_text({"active_orders": data}) == "SCD/TEDS"


@pytest.mark.parametrize("name", [
    "Do not apply sequential compression device", "Do not apply TED stockings",
    "Remove TED stockings", "Discontinue sequential compression device",
    "[Held by provider] Apply TED stockings", "SCD assessment",
    "TED stockings education", "TED stocking documentation",
    "Review TED stockings", "TED stockings refused", "TED stockings not indicated",
    "Sequential compression device contraindicated", "Monitor SCD compliance",
])
def test_narrative_negative_or_non_application_orders_do_not_create_flags(name):
    data = parsed(source(name))
    assert "mechanical_prophylaxis" not in data
    assert mechanical_prophylaxis_text({"active_orders": data}) == ""


@pytest.mark.parametrize("category", ["Medications", "Consult", "Respiratory Care"])
def test_device_mentions_in_other_order_categories_do_not_count(category):
    data = parsed(source("Apply sequential compression device", "Apply TED stockings", category=category))
    assert "mechanical_prophylaxis" not in data


def test_comment_mentions_do_not_create_orders():
    text = ("Active Orders\nNursing\n" + order("Monitor intake and output",
            "\t\tOrder Comments: Apply sequential compression device\n"
            "\t\tApply TED stockings\n"
            "Apply sequential compression device\n"))
    data = parsed(text)
    assert "mechanical_prophylaxis" not in data
    assert mechanical_prophylaxis_text({"active_orders": data}) == ""


@pytest.mark.parametrize("name", ["Apply sequential compression device", "Apply TED stockings"])
@pytest.mark.parametrize("status", ["Discontinued", "Completed", "Canceled", "Held by provider", "Unknown"])
def test_inactive_or_unclear_order_status_is_not_rendered(name, status):
    result = parse_active_orders("Active Orders\nNursing\n" + order(name, "\t\tOrder Status: " + status + "\n"))
    assert result.error
    assert result.data is None
    assert mechanical_prophylaxis_text({"active_orders": result.data}) == ""


@pytest.mark.parametrize("name", [
    "Apply sequential compression device (Discontinued)",
    "Apply TED stockings (Held)", "TED hose on hold", "Apply SCD (Canceled)",
])
def test_inactive_title_is_rejected(name):
    result = parse_active_orders(source(name))
    assert result.error
    assert result.data is None


@pytest.mark.parametrize("name", ["Apply sequential compression device", "Apply TED stockings"])
@pytest.mark.parametrize("tail", ["", "\t\tFrequency: Until discontinued\n",
                                  "\t\tNumber of Occurrences: Until Specified\n"])
def test_truncated_relevant_device_order_fails_closed(name, tail):
    result = parse_active_orders("Active Orders\nNursing\n\t" + name + "\n" + tail)
    assert result.error
    assert result.data is None


def test_unreadable_deeply_indented_content_in_device_order_fails_closed():
    result = parse_active_orders(source("Apply TED stockings") + "\t\tUNRECOGNIZED_FIELDS\n")
    assert result.error
    assert result.data is None


def test_legacy_snapshot_and_no_order_snapshot_keep_original_structure():
    legacy = {"schema": 1, "rows": [], "capd_ordered": False}
    validate_active_orders(legacy)
    assert parsed(source("Monitor intake and output")) == legacy
    assert mechanical_prophylaxis_text({"active_orders": legacy}) == ""
    assert mechanical_prophylaxis_text({}) == ""
    assert mechanical_prophylaxis_text(None) == ""


def test_rejected_current_source_hides_stale_mechanical_flags():
    data = parsed(source("Apply TED stockings", "Apply SCD"))
    assert mechanical_prophylaxis_text({"active_orders": data, "import_warnings": {"ah": []}}) == ""
    assert mechanical_prophylaxis_text({"active_orders": data, "import_warnings": {"y": []}}) == "SCD/TEDS"
    assert mechanical_prophylaxis_text({"active_orders": data, "import_warnings": "invalid"}) == ""


@pytest.mark.parametrize("mechanical", [None, "SCD", True, ["SCD", "SCD"], ["TEDS", "SCD"],
                                       ["OTHER"], [[]], ["SCD", "TEDS", "SCD"]])
def test_invalid_mechanical_snapshot_is_not_accepted(mechanical):
    data = {"schema": 1, "rows": [], "capd_ordered": False,
            "mechanical_prophylaxis": mechanical}
    with pytest.raises(ValueError):
        validate_active_orders(data)
    assert mechanical_prophylaxis_text({"active_orders": data}) == ""


def test_capd_and_lab_schedule_remain_independent_of_mechanical_flags():
    text = (source("Apply TED stockings", "Apply SCD", "Cornell Assessment of Pediatric Delirium")
            + "Lab\n\tCBC and differential\n\t\tFrequency: Daily\n"
              "\t\tNumber of Occurrences: Until Specified\n")
    data = parsed(text)
    before = deepcopy(data)
    assert active_orders_text(data) == "Labs: CBC QD\nCAPD screening"
    assert capd_order_status({"active_orders": data}) is True
    assert mechanical_prophylaxis_text({"active_orders": data}) == "SCD/TEDS"
    assert data == before
