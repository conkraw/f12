"""Template preservation and safe insertion checks for Word note downloads."""
from collections import Counter
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

import note_word
from note_word import NoteWordError, TEMPLATE_FILES, render_note_docx


NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
W = "{" + NS["w"] + "}"
CLINICAL_TABLES = {
    "NEUROLOGY", "RESPIRATORY", "CARDIOVASCULAR", "HEMATOLOGY", "INFECTIOUS DISEASES",
    "FLUIDS ELECTROLYTES NUTRITION/GASTROINTESTINAL",
}
SOURCE_HEADING_LABELS = {
    "NEUROLOGY", "PHYSICAL EXAMINATION", "CEREBRAL OXIMETRY MONITORING", "SEDATION MONITORING",
    "MEDICATIONS", "INTRACRANIAL PRESSURE MONITORING", "PERTINENT IMAGING OR LABORATORY DATA",
    "GLASGOW COMA SCALE", "PERTINENT ELECTROENCEPHALOGRAM DATA", "PERTINENT IMAGING DATA",
    "PERTINENT LABORATORY DATA", "RESPIRATORY", "VITAL SIGNS", "CHEST RADIOGRAPH INTERPRETATION",
    "DEVICE OVERVIEW", "INVASIVE MECHANICAL VENTILATOR SETTINGS", "CPAP TRIAL REPORT",
    "NON-INVASIVE MECHANICAL VENTILATOR SETTINGS", "CARDIOVASCULAR", "LINES",
    "EXTRACORPOREAL LIFE SUPPORT", "PACEMAKER", "ELECTROCARDIOGRAPHIC INTERPRETATION",
    "CARDIAC IMAGING DATA", "FLUIDS ELECTROLYTES NUTRITION/GASTROINTESTINAL", "ANTROPOMETRICS",
    "FEEDS, DIET AND FLUIDS", "INTAKE / OUTPUT (LAST 24 HOURS)", "DETAILED REVIEW", "DEVICES",
    "ABDOMINAL IMAGING INTERPRETATION", "HEMATOLOGY", "INFECTIOUS DISEASES", "CULTURE DATA",
    "RESPIRATORY VIRAL PANEL DATA", "MRSA SCREEN",
}


def package(data):
    with ZipFile(BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _aptos_12_nodes(props):
    """Only these exact settings may be excluded from byte comparisons."""
    expected = {
        "rFonts": {note_word._W + key: "Aptos" for key in ("ascii", "hAnsi", "eastAsia", "cs")},
        "sz": {note_word._W + "val": "24"},
        "szCs": {note_word._W + "val": "24"},
    }
    nodes = []
    for tag, attrs in expected.items():
        node, = [n for n in props.children if n.name == note_word._W + tag]
        assert node.attributes == attrs and not node.children and not node.text
        nodes.append(node)
    return nodes


def without_export_font(document):
    """Undo only the direct font settings and wrappers added for those settings."""
    # The source templates have no direct font or size on runs or paragraph marks.
    if b"<w:rFonts" not in document:
        return document
    root = note_word._parse_xml(document)
    edits = []
    for props in note_word._nodes(root, "rPr"):
        fonts = _aptos_12_nodes(props)
        if len(props.children) == len(fonts) and not props.attributes and not props.text:
            edits.append((props.start, props.end, b""))
        else:
            edits.extend((n.start, n.end, b"") for n in fonts)
    return note_word._apply_edits(document, edits)


def assert_preserved_resources(original, generated):
    """Reverse just the two permitted style edits and compare all supporting parts."""
    assert set(original) == set(generated)
    for name in original:
        if name not in {"word/document.xml", "word/styles.xml"}:
            assert original[name] == generated[name], name
    before, after = original["word/styles.xml"], generated["word/styles.xml"]
    source = note_word._parse_xml(before)
    output = note_word._parse_xml(after)
    original_defaults, = note_word._nodes(source, "rPrDefault")
    original_font, = note_word._nodes(original_defaults, "rFonts")
    defaults, = note_word._nodes(output, "rPrDefault")
    default_run, = note_word._nodes(defaults, "rPr")
    font, _, _ = _aptos_12_nodes(default_run)
    normal, = [style for style in note_word._nodes(output, "style")
               if style.attributes.get(note_word._W + "styleId") == "Normal"]
    normal_run, = [node for node in normal.children if node.name == note_word._W + "rPr"]
    assert normal_run.children == _aptos_12_nodes(normal_run)
    assert not normal_run.attributes and not normal_run.text
    assert note_word._apply_edits(after, [
        (font.start, font.end, before[original_font.start:original_font.end]),
        (normal_run.start, normal_run.end, b""),
    ]) == before


def without_export_layout(document):
    """Compare all original bytes except approved font, table and pagination settings.

    Independent layout tests check the widths, column proportions, and placement.
    Keep paragraph alignment, shading, borders, margins and all spans in the comparison.
    """
    document = without_export_font(document)
    root = note_word._parse_xml(document)
    removals = set()
    for table in note_word._nodes(root, "tbl"):
        for parent, allowed in (("tblPr", ("tblW", "tblInd", "jc")),
                                ("trPr", ("jc",)), ("tblGrid", ("gridCol",)), ("tcPr", ("tcW",))):
            for props in note_word._nodes(table, parent):
                removals.update((node.start, node.end) for node in props.children
                                if node.name in {note_word._W + key for key in allowed})
        first = next(note_word._nodes(table, "p"), None)
        if first is not None and note_word._text(first).strip() == "PLAN":
            removals.update((node.start, node.end) for node in note_word._nodes(first, "keepNext"))
        if first is None or note_word._text(first).strip() not in CLINICAL_TABLES:
            continue
        rows = [node for node in table.children if node.name == note_word._W + "tr"]
        for row in rows[:-1]:
            cells = [node for node in row.children if node.name == note_word._W + "tc"]
            if len(cells) != 1:
                continue
            visible = [p for p in note_word._nodes(cells[0], "p") if note_word._text(p).strip()]
            if len(visible) != 1 or note_word._text(visible[0]).strip() not in SOURCE_HEADING_LABELS:
                continue
            properties = next((node for node in visible[0].children if node.name == note_word._W + "pPr"), None)
            if properties is None:
                continue
            other = [node for node in properties.children if node.name != note_word._W + "keepNext"]
            if not other and not properties.attributes and not "".join(properties.text).strip():
                removals.add((properties.start, properties.end))
            else:
                removals.update((node.start, node.end) for node in properties.children if node.name == note_word._W + "keepNext")
    for start, end in sorted(removals, reverse=True):
        document = document[:start] + document[end:]
    return document


def tree(data, *, normalize_export_layout=False):
    document = package(data)["word/document.xml"]
    return ET.fromstring(without_export_layout(document) if normalize_export_layout else document)


def text(node):
    return "".join(item.text or "" for item in node.iter(W + "t"))


def section_table(root, label):
    for table in root.iter(W + "tbl"):
        paragraph = next(table.iter(W + "p"))
        if text(paragraph).strip() == label:
            return table
    raise AssertionError("Missing test section")


def medication_cell(table):
    rows = table.findall("w:tr", NS)
    for index, row in enumerate(rows[:-1]):
        if any(text(cell).strip() == "MEDICATIONS" for cell in row.findall("w:tc", NS)):
            return rows[index + 1].find("w:tc", NS)
    raise AssertionError("Missing test medication cell")


def sample_result():
    return {
        "medications": {"sections": {
            "Neurologic": {"Drips": ["Fentanyl at 2 mcg/kg/hr"], "Scheduled": ["Clobazam 100 mg Q12H"], "PRN": ["Fentanyl 20 mcg Q1H PRN"]},
            "Respiratory": {"Drips": [], "Scheduled": ["Albuterol 2.5 mg Q4H"], "PRN": []},
            "Cardiovascular": {"Drips": ["Milrinone at 0.5 mcg/kg/min"], "Scheduled": [], "PRN": []},
            "FEN / GI": {"Drips": [], "Scheduled": ["Pantoprazole 20 mg Q24H"], "PRN": []},
            "Hematology": {"Drips": [], "Scheduled": ["Ferrous sulfate 15 mg Daily"], "PRN": []},
            "Infectious Disease": {"Drips": [], "Scheduled": ["Ceftriaxone 500 mg Q24H"], "PRN": []},
            "Other Medications": {"Drips": [], "Scheduled": ["Unmapped example 1 mg Daily"], "PRN": []},
        }},
        "selected_plan_tokens": ["@ACKZATRISKFORGASTRICULCERS@", "@ACKZRHINOVIRUS@"],
        "phrase_style": "at",
    }


def test_empty_attestation_keeps_template_parts_and_adds_required_closing_phrase():
    result = {"medications": {"sections": {}}, "selected_plan_tokens": []}
    original = package(TEMPLATE_FILES["attestation"].read_bytes())
    generated = package(render_note_docx(result, note_type="attestation"))
    assert_preserved_resources(original, generated)
    root = ET.fromstring(generated["word/document.xml"])
    assert text(root).count("@ACKZCRITICALCARETIME@") == 1
    assert [text(p) for p in root.iter(W + "p")][-1] == "@ACKZCRITICALCARETIME@"
    assert "None" not in text(root)


def test_empty_progress_marks_standard_medication_sections_none_and_keeps_template_resources():
    original_data = TEMPLATE_FILES["progress"].read_bytes()
    original = package(original_data)
    source = original["word/document.xml"]
    assert source.count(b"<w:t>***</w:t>") == 2
    result = {"medications": {"sections": {}}, "selected_plan_tokens": []}
    generated_data = render_note_docx(result)
    generated_parts = package(generated_data)
    assert_preserved_resources(original, generated_parts)
    document = tree(generated_data)
    for label in ("HEMATOLOGY", "INFECTIOUS DISEASES"):
        cell = medication_cell(section_table(document, label))
        assert [text(p) for p in cell.findall("w:p", NS)] == ["None"]
        assert cell.find("w:p/w:pPr/w:jc", NS).get(W + "val") == "left"
    assert sum(text(p) == "None" for p in document.iter(W + "p")) == 6
    assert "with ***." in text(section_table(document, "ASSESSMENT"))
    assert text(document).count("***") == 1
    assert TEMPLATE_FILES["progress"].read_bytes() == original_data


@pytest.mark.parametrize("note_type", ["progress", "attestation"])
def test_original_formatting_and_properties_are_preserved_except_export_layout(note_type):
    original_data = TEMPLATE_FILES[note_type].read_bytes()
    generated_data = render_note_docx(sample_result(), note_type=note_type)
    original_parts, generated_parts = package(original_data), package(generated_data)
    assert_preserved_resources(original_parts, generated_parts)
    original, generated = tree(original_data, normalize_export_layout=True), tree(generated_data, normalize_export_layout=True)
    old_paragraphs = Counter(ET.tostring(p) for p in original.iter(W + "p"))
    if note_type == "progress":
        for label in ("HEMATOLOGY", "INFECTIOUS DISEASES"):
            cell = medication_cell(section_table(original, label))
            placeholder = next(p for p in cell.iter(W + "p") if text(p) == "***")
            old_paragraphs.subtract([ET.tostring(placeholder)])
    body = list(original.find("w:body", NS))
    plan = section_table(original, "PLAN")
    for node in body[body.index(plan) + 1:]:
        if node.tag != W + "p" or any(child.tag != W + "pPr" for child in node):
            break
        # Empty Plan paragraphs and the two designated medication placeholders
        # are the only original paragraphs that may be filled or consumed.
        old_paragraphs.subtract([ET.tostring(node)])
    old_paragraphs += Counter()
    new_paragraphs = Counter(ET.tostring(p) for p in generated.iter(W + "p"))
    assert not (old_paragraphs - new_paragraphs)
    for tag in ("tblPr", "trPr", "tcPr", "sectPr"):
        assert [ET.tostring(node) for node in original.iter(W + tag)] == [ET.tostring(node) for node in generated.iter(W + tag)]
    size = generated.find(".//w:sectPr/w:pgSz", NS)
    assert size.get(W + "orient") == "landscape"


def test_medications_are_below_smartlists_and_inside_the_correct_original_cells():
    result = sample_result()
    before = deepcopy(result)
    document = tree(render_note_docx(result))
    body = document.find("w:body", NS)
    values = [text(child) for child in body]
    for token, medication in (
        ("{CKNEUROSMARTLIST:45213}", "Clobazam 100 mg Q12H"),
        ("{CKRESPLIST:45220}", "Albuterol 2.5 mg Q4H"),
        ("{CKCVLIST:45328}", "Milrinone at 0.5 mcg/kg/min"),
        ("{ACKFENGI:45365}", "Pantoprazole 20 mg Q24H"),
    ):
        assert values.index(token) < values.index(medication)
    heme = section_table(document, "HEMATOLOGY")
    infectious = section_table(document, "INFECTIOUS DISEASES")
    for section, medication in ((heme, "Ferrous sulfate 15 mg Daily"), (infectious, "Ceftriaxone 500 mg Q24H")):
        cell = medication_cell(section)
        assert medication in text(cell)
        assert [text(p) for p in cell.iter(W + "p")] == ["Scheduled:", medication]
    assert "Unmapped example 1 mg Daily" in text(document)
    assert "ADDITIONAL MEDICATIONS" in text(document)
    assert "MEDICATIONS FOR REVIEW" not in text(document)
    assert "MEDICATIONS IN REVIEW" not in text(document)
    assert text(document).count("***") == 1
    assert "with ***." in text(section_table(document, "ASSESSMENT"))
    assert result == before


def test_attestation_ignores_medications_and_preserves_every_exam_smartlist():
    result = sample_result()
    result["text"] = "Fentanyl SHOULD NOT APPEAR even if plain text contains medication lists"
    document = tree(render_note_docx(result, note_type="attestation"))
    output = text(document)
    assert "Fentanyl" not in output
    assert "MEDICATIONS FOR REVIEW" not in output
    assert "Clobazam" not in output and "Pantoprazole" not in output
    for token in ("{ACKNEUROEXAM:45450}", "{ACKRESPEXAM:45451}", "{ACKCVEXAM:45452}", "{ACKABDEXAM:45453}", "{CKCLININDICATIONS:45218}"):
        assert output.count(token) == 1
    assert "I personally examined the patient separately" in output
    assert "@ACKZATRISKFORGASTRICULCERS@" in output
    assert "@ACKZRHINOVIRUS@" in output
    assert text(section_table(document, "ASSESSMENT")) == text(section_table(tree(TEMPLATE_FILES["attestation"].read_bytes()), "ASSESSMENT"))


def test_special_characters_are_xml_escaped_without_changing_the_medication_text():
    value = 'Example A & B <comparison> 5 µg with "quoted" text'
    result = {"medications": {"sections": {"Neurologic": {"Scheduled": [value]}}}, "selected_plan_tokens": []}
    output = render_note_docx(result)
    assert value in text(tree(output))
    assert b"A &amp; B &lt;comparison&gt;" in package(output)["word/document.xml"]


def write_with_document(source_data, document, path):
    with ZipFile(BytesIO(source_data)) as original, ZipFile(path, "w") as updated:
        for info in original.infolist():
            updated.writestr(info, document if info.filename == "word/document.xml" else original.read(info.filename))


def test_anchor_split_across_word_runs_is_found_without_rewriting_those_runs(tmp_path, monkeypatch):
    original = TEMPLATE_FILES["progress"].read_bytes()
    source = package(original)["word/document.xml"]
    before = b"<w:t>{CKNEUROSMARTLIST:45213}</w:t>"
    split = b"<w:t>{CKNEURO</w:t></w:r><w:r><w:t>SMARTLIST:45213}</w:t>"
    assert before in source
    changed = source.replace(before, split, 1)
    path = tmp_path / "split_anchor.docx"
    write_with_document(original, changed, path)
    monkeypatch.setitem(TEMPLATE_FILES, "progress", path)
    output = render_note_docx(sample_result())
    assert split in without_export_font(package(output)["word/document.xml"])
    assert text(tree(output)).count("{CKNEUROSMARTLIST:45213}") == 1
    assert "Fentanyl at 2 mcg/kg/hr" in text(tree(output))


@pytest.mark.parametrize("populated", [False, True])
def test_only_medication_placeholders_are_removed_when_split_across_word_runs(tmp_path, monkeypatch, populated):
    original = TEMPLATE_FILES["progress"].read_bytes()
    source = package(original)["word/document.xml"]
    split = b"<w:t>*</w:t></w:r><w:r><w:t>**</w:t>"
    changed = source.replace(b"<w:t>***</w:t>", split)
    assert changed.count(split) == 2
    path = tmp_path / "split_medication_placeholders.docx"
    write_with_document(original, changed, path)
    template_before = path.read_bytes()
    monkeypatch.setitem(TEMPLATE_FILES, "progress", path)
    result = sample_result() if populated else {"selected_plan_tokens": []}
    generated = render_note_docx(result)
    document = tree(generated)
    for label in ("HEMATOLOGY", "INFECTIOUS DISEASES"):
        cell = medication_cell(section_table(document, label))
        assert "*" not in text(cell)
        assert cell.find("w:p", NS) is not None
        if populated:
            assert [text(p) for p in cell.iter(W + "p")][0] == "Scheduled:"
        else:
            assert [text(p) for p in cell.iter(W + "p")] == ["None"]
    assert "with ***." in text(section_table(document, "ASSESSMENT"))
    assert path.read_bytes() == template_before
    assert package(path.read_bytes())["word/document.xml"] == changed


def test_large_medication_lists_use_wrapping_paragraphs_without_fixed_height_or_keep_chains():
    medications = [f"Synthetic medication {number} 10 mg Q12H with a deliberately long descriptive formulation" for number in range(120)]
    result = {"medications": {"sections": {"Hematology": {"Scheduled": medications}}}, "selected_plan_tokens": []}
    root = tree(render_note_docx(result))
    heme = section_table(root, "HEMATOLOGY")
    paragraphs = {text(p).removeprefix("Scheduled: "): p for p in heme.iter(W + "p")}
    assert all(item in paragraphs for item in medications)
    for item in medications:
        assert paragraphs[item].find("w:pPr/w:keepNext", NS).get(W + "val") == "0"
        assert paragraphs[item].find("w:pPr/w:keepLines", NS).get(W + "val") == "0"
    assert not root.findall('.//w:trHeight[@w:hRule="exact"]', NS)
    assert not root.findall(".//w:tcPr/w:noWrap", NS)


def test_dot_phrase_fallback_uses_only_selected_phrases_and_deduplicates():
    result = {"phrase_style": "dot", "suggestions": [
        {"phrase": "ACKZTBI", "selected": True},
        {"phrase": "ACKZTBI", "selected": True},
        {"phrase": "ACKZSEPSIS", "selected": False},
        {"phrase": "", "selected": True},
    ]}
    output = text(tree(render_note_docx(result, note_type="attestation")))
    assert output.count(".ACKZTBI") == 1
    assert "ACKZSEPSIS" not in output


@pytest.mark.parametrize("note_type", ["progress", "attestation"])
@pytest.mark.parametrize("tokens", [["@ACKZTBI@"], ["@ACKZTBI@", "@ACKZRHINOVIRUS@", "@ACKZATRISKFORGASTRICULCERS@"]])
def test_selected_plan_tokens_consume_empty_tail_placeholders_without_blank_paragraphs(note_type, tokens):
    document = tree(render_note_docx({"selected_plan_tokens": tokens}, note_type=note_type))
    body = list(document.find("w:body", NS))
    plan = section_table(document, "PLAN")
    tail = body[body.index(plan) + 1:]
    assert [text(node) for node in tail if node.tag == W + "p"] == tokens + ["@ACKZCRITICALCARETIME@"]
    assert tail[-1].tag == W + "sectPr"


def test_empty_plan_paragraph_with_a_bookmark_is_never_consumed(tmp_path, monkeypatch):
    original = TEMPLATE_FILES["progress"].read_bytes()
    source = package(original)["word/document.xml"]
    root = note_word._parse_xml(source)
    plan = note_word._table(root, "PLAN")
    placeholder = note_word._empty_plan_placeholders(root, plan)[0]
    bookmark = b'<w:bookmarkStart w:id="101" w:name="PreserveThis"/><w:bookmarkEnd w:id="101"/>'
    protected = source[placeholder.start:placeholder.close_start] + bookmark + source[placeholder.close_start:placeholder.end]
    changed = source[:placeholder.start] + protected + source[placeholder.end:]
    path = tmp_path / "bookmarked_plan.docx"
    write_with_document(original, changed, path)
    monkeypatch.setitem(TEMPLATE_FILES, "progress", path)
    output = render_note_docx({"selected_plan_tokens": ["@ACKZTBI@"]})
    assert protected in without_export_font(package(output)["word/document.xml"])


@pytest.mark.parametrize("empty_xml", [b"<w:p/>", b"<w:p></w:p>"])
def test_plan_placeholder_supports_both_empty_xml_paragraph_forms(tmp_path, monkeypatch, empty_xml):
    original = TEMPLATE_FILES["progress"].read_bytes()
    source = package(original)["word/document.xml"]
    root = note_word._parse_xml(source)
    plan = note_word._table(root, "PLAN")
    placeholder = note_word._empty_plan_placeholders(root, plan)[0]
    changed = source[:placeholder.start] + empty_xml + source[placeholder.end:]
    path = tmp_path / "empty_plan_forms.docx"
    write_with_document(original, changed, path)
    monkeypatch.setitem(TEMPLATE_FILES, "progress", path)
    document = tree(render_note_docx({"selected_plan_tokens": ["@ACKZTBI@"]}))
    body = list(document.find("w:body", NS))
    plan_table = section_table(document, "PLAN")
    tail = body[body.index(plan_table) + 1:]
    assert [text(node) for node in tail if node.tag == W + "p"] == ["@ACKZTBI@", "@ACKZCRITICALCARETIME@"]
    assert tail[-1].tag == W + "sectPr"


def test_missing_template_fails_with_a_clear_static_message(tmp_path, monkeypatch):
    monkeypatch.setitem(TEMPLATE_FILES, "progress", tmp_path / "missing.docx")
    with pytest.raises(NoteWordError, match="template is missing or unavailable"):
        render_note_docx(sample_result())


def test_missing_required_anchor_fails_instead_of_silently_dropping_medications(tmp_path, monkeypatch):
    original = TEMPLATE_FILES["progress"].read_bytes()
    changed = package(original)["word/document.xml"].replace(b"{CKNEUROSMARTLIST:45213}", b"REMOVEDANCHOR")
    path = tmp_path / "missing_anchor.docx"
    write_with_document(original, changed, path)
    monkeypatch.setitem(TEMPLATE_FILES, "progress", path)
    with pytest.raises(NoteWordError, match="required note placeholder"):
        render_note_docx(sample_result())


@pytest.mark.parametrize("token", ["@ACKZTBI@\nEXAM", "<w:t>INJECTED</w:t>", "@UNFINISHED"])
def test_invalid_plan_tokens_cannot_add_unreviewed_text(token):
    with pytest.raises(NoteWordError, match="valid Epic phrase token"):
        render_note_docx({"selected_plan_tokens": [token]}, note_type="attestation")


@pytest.mark.parametrize("alignment", ["center", "right"])
def test_medications_override_source_alignment_without_changing_the_assessment(tmp_path, monkeypatch, alignment):
    original = TEMPLATE_FILES["progress"].read_bytes()
    source = package(original)["word/document.xml"]
    root = note_word._parse_xml(source)
    assessment = next(p for p in note_word._nodes(root, "p") if note_word._text(p).startswith("The patient is a "))
    properties = next(node for node in assessment.children if node.name == note_word._W + "pPr")
    changed = source[:properties.close_start] + ('<w:jc w:val="' + alignment + '"/>').encode() + source[properties.close_start:]
    path = tmp_path / "aligned_assessment.docx"
    write_with_document(original, changed, path)
    monkeypatch.setitem(TEMPLATE_FILES, "progress", path)
    result = sample_result()
    result["medications"]["sections"]["Respiratory"] = {}
    generated = tree(render_note_docx(result))
    medication_values = {
        value for groups in result["medications"]["sections"].values()
        for values in groups.values() for value in values
    }
    medication_values.update({"Drips:", "Scheduled:", "PRNs:", "None", "ADDITIONAL MEDICATIONS", "Other Medications"})
    actual = {}
    for paragraph in generated.iter(W + "p"):
        if text(paragraph) in medication_values:
            actual[text(paragraph)] = paragraph
            assert [node.get(W + "val") for node in paragraph.findall("w:pPr/w:jc", NS)] == ["left"]
    assert set(actual) == medication_values
    assessment = next(p for p in generated.iter(W + "p") if text(p).startswith("The patient is a "))
    assert assessment.find("w:pPr/w:jc", NS).get(W + "val") == alignment


@pytest.mark.parametrize("note_type", ["progress", "attestation"])
def test_invalid_phrase_style_is_rejected_even_with_supplied_plan_tokens(note_type):
    with pytest.raises(NoteWordError, match="phrase format is invalid"):
        render_note_docx({"phrase_style": "invalid", "selected_plan_tokens": []}, note_type=note_type)
