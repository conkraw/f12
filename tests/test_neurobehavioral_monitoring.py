"""CAPD presentation is independent of airway and sedation template choice."""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile
import xml.etree.ElementTree as ET

import pytest

from capd import has_current_capd, parse_capd
from models import new_sheet, automatic_vitals
from note_neuro import NEURO_TEMPLATE_FILES, select_neuro_variant
from note_word import render_note_docx


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def text(node):
    return "".join(part.text or "" for part in node.iter(W + "t"))


def neuro_table(data):
    with ZipFile(BytesIO(data)) as package:
        root = ET.fromstring(package.read("word/document.xml"))
    return next(table for table in root.iter(W + "tbl")
                if text(next(table.iter(W + "p"))) == "NEUROLOGY")


@pytest.mark.parametrize("variant", sorted(NEURO_TEMPLATE_FILES))
def test_capd_moves_to_own_section_for_every_neurologic_template(variant):
    original = NEURO_TEMPLATE_FILES[variant].read_bytes()
    result = {"neuro_variant": variant, "neurobehavioral_monitoring": True,
              "selected_plan_tokens": []}
    table = neuro_table(render_note_docx(result))
    rows = list(table.findall(W + "tr"))
    labels = [text(row) for row in rows]
    heading = labels.index("Neurobehavioral Monitoring")
    assert labels[heading + 1].strip() == "CAPD:@FLOW(3040112221)@"
    assert labels[heading + 2] == "MEDICATIONS"
    assert sum(label.startswith("CAPD:") for label in labels) == 1
    assert all("CAPD:" not in label for label in labels[:heading])
    assert rows[heading].find(".//" + W + "keepNext") is not None
    assert "{ACKNEUROEXAM:45450}" in text(table)
    assert NEURO_TEMPLATE_FILES[variant].read_bytes() == original


@pytest.mark.parametrize("variant", sorted(NEURO_TEMPLATE_FILES))
def test_absent_score_removes_only_capd_section_and_preserves_other_monitoring(variant):
    source = neuro_table(NEURO_TEMPLATE_FILES[variant].read_bytes())
    table = neuro_table(render_note_docx({"neuro_variant": variant,
                                        "neurobehavioral_monitoring": False,
                                        "selected_plan_tokens": []}))
    result = text(table)
    assert "CAPD:" not in result and "Neurobehavioral Monitoring" not in result
    for token in ("SBS Score:", "WAT-1:", "{ICPMONITORSITE:45483}", "{ACKNIMAGES:45359}"):
        assert result.count(token) == text(source).count(token)


@pytest.mark.parametrize("score", ["0", "4", "12"])
def test_capd_does_not_establish_extubation_and_is_visible_with_any_airway_status(score):
    sheet = new_sheet("P4102")
    sheet["neuro_vitals"]["y"] = parse_capd("CAPD: " + score).rows
    sheet["fields"]["Respiratory"] = "Room air"
    before = deepcopy(sheet)
    assert has_current_capd(sheet)
    assert select_neuro_variant(sheet)["variant"] == "none"
    assert "Neurobehavioral Monitoring\nCAPD: " + score in automatic_vitals(sheet)["Neurologic"]
    assert sheet == before
    sheet["fields"]["Respiratory"] = "Currently intubated"
    assert select_neuro_variant(sheet)["variant"] == "intubated"
    sheet["fields"]["Respiratory"] = "Extubated today"
    assert select_neuro_variant(sheet)["variant"] == "extubated"


def test_missing_excluded_or_failed_capd_does_not_create_a_section():
    sheet = new_sheet("P4102")
    assert not has_current_capd(sheet)
    assert "Neurobehavioral Monitoring" not in automatic_vitals(sheet).get("Neurologic", "")
    sheet["neuro_vitals"]["y"] = parse_capd("CAPD: 0").rows
    sheet["neuro_vitals"]["y"][0]["include"] = False
    assert not has_current_capd(sheet)
    assert "Neurobehavioral Monitoring" not in automatic_vitals(sheet).get("Neurologic", "")
    sheet["neuro_vitals"]["y"][0]["include"] = True
    sheet["import_warnings"]["y"] = [{"action": "capd_hidden"}]
    assert not has_current_capd(sheet)
    assert "Neurobehavioral Monitoring" not in automatic_vitals(sheet).get("Neurologic", "")
