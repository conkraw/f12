"""Verify actual DOCX settings, including text inserted into optional tables."""
from io import BytesIO
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from models import new_sheet
from note_batch import BATCH_KEY, create_note_batch
from note_utility import DRAFT_KEY, create_note_draft
import note_word as word


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def check_font(owner):
    props, = owner.findall(W + "rPr")
    face, = props.findall(W + "rFonts")
    assert face.attrib == {W + script: "Aptos" for script in ("ascii", "hAnsi", "eastAsia", "cs")}
    for tag in ("sz", "szCs"):
        size, = props.findall(W + tag)
        assert size.get(W + "val") == "24"


def check_document(data):
    with ZipFile(BytesIO(data)) as package:
        assert package.testzip() is None
        body = package.read("word/document.xml")
        styles = package.read("word/styles.xml")
    doc = ET.fromstring(body)
    defaults = ET.fromstring(styles)
    check_font(defaults.find(W + "docDefaults/" + W + "rPrDefault"))
    check_font(defaults.find(W + "style[@" + W + "styleId='Normal']"))
    assert list(doc.iter(W + "tbl"))
    for p in doc.iter(W + "p"):
        check_font(p.find(W + "pPr"))
    for run in doc.iter(W + "r"):
        check_font(run)
    assert word._note_font(body) == body
    assert word._note_style_defaults(styles) == styles
    return "".join(node.text or "" for node in doc.iter(W + "t"))


@pytest.mark.parametrize("kind", ["progress", "attestation"])
def test_single_and_batch_use_explicit_aptos_including_blank_cells(kind):
    sheet = new_sheet("P4101")
    sheet["fields"]["Diagnoses"] = "Synthetic case"
    state = {}
    options = dict(authorize=lambda: True, settings={}, note_type=kind)
    assert create_note_draft(state, sheet, **options)
    text = check_document(state[DRAFT_KEY]["word_bytes"])
    assert text.count("@ACKZCRITICALCARETIME@") == 1
    assert create_note_batch(state, {sheet["room"]: sheet}, **options)
    with ZipFile(BytesIO(state[BATCH_KEY]["zip_bytes"])) as batch:
        filename, = batch.namelist()
        assert check_document(batch.read(filename)) == text


@pytest.mark.parametrize("option, variant", [
    (option, variant)
    for option, templates in (("neuro_variant", word.NEURO_TEMPLATE_FILES),
                              ("respiratory_variant", word.RESP_TEMPLATE_FILES),
                              ("cardiovascular_variant", word.CV_TEMPLATE_FILES),
                              ("fengi_variant", word.FENGI_TEMPLATE_FILES))
    for variant in templates
])
def test_smartlinks_generated_medications_and_all_section_templates(option, variant):
    result = {option: variant, "selected_plan_tokens": ["@EXAMPLE@"],
              "medications": {"sections": {"Hematology": {"Scheduled": ["A & B <example>"]}}}}
    text = check_document(word.render_note_docx(result))
    assert text.count("@EXAMPLE@") == text.count("A & B <example>") == 1


def test_direct_overrides_are_replaced_and_other_run_properties_survive():
    xml = (
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b'<w:body><w:p/><w:p><w:pPr/><w:r><w:rPr/></w:r><w:r><w:rPr>'
        b'<w:rStyle w:val="Emphasis"/><w:rFonts w:asciiTheme="majorHAnsi"/><w:b/><w:i/>'
        b'<w:color w:val="0000FF"/><w:sz w:val="18"/><w:szCs w:val="20"/><w:u w:val="single"/>'
        b'</w:rPr><w:t>@EXAMPLE@</w:t></w:r></w:p></w:body></w:document>'
    )
    rendered = ET.fromstring(word._note_font(xml))
    for p in rendered.iter(W + "p"):
        check_font(p.find(W + "pPr"))
    empty, text = rendered.iter(W + "r")
    check_font(empty)
    check_font(text)
    assert [x.tag for x in text.find(W + "rPr")] == [
        W + x for x in ("rStyle", "rFonts", "b", "i", "color", "sz", "szCs", "u")]
    assert text.find(W + "t").text == "@EXAMPLE@"
