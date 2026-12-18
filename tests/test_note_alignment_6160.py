"""Copy-friendly Word table layout across all supplied note variants."""
from io import BytesIO
from zipfile import ZipFile
import xml.etree.ElementTree as ET

import pytest

from models import new_sheet
from note_batch import BATCH_KEY, create_note_batch
import note_word as word

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def body_xml(document):
    with ZipFile(BytesIO(document)) as archive:
        return archive.read("word/document.xml")


def grid_widths(table):
    return [int(col.get(W + "w")) for col in table.find(W + "tblGrid").findall(W + "gridCol")]


def verify_layout(data, expected_count, width=12960):
    root = ET.fromstring(data)
    tables = root.find(W + "body").findall(W + "tbl")
    assert len(tables) == expected_count
    assert len(list(root.iter(W + "tbl"))) == expected_count
    for table in tables:
        props = table.find(W + "tblPr")
        assert [x.attrib for x in props.findall(W + "jc")] == [{W + "val": "left"}]
        assert [x.attrib for x in props.findall(W + "tblInd")] == [{W + "w": "0", W + "type": "dxa"}]
        assert [x.attrib for x in props.findall(W + "tblW")] == [{W + "w": "5000", W + "type": "pct"}]
        assert props.find(W + "tblLayout").get(W + "type") == "fixed"
        assert props.find(W + "tblpPr") is None
        grid = grid_widths(table)
        assert min(grid) > 0 and sum(grid) == width
        for row in table.findall(W + "tr"):
            start = 0
            percent = 0
            for cell in row.findall(W + "tc"):
                props = cell.find(W + "tcPr")
                span = props.find(W + "gridSpan")
                count = int(span.get(W + "val")) if span is not None else 1
                start += count
                tc_width, = props.findall(W + "tcW")
                assert tc_width.get(W + "type") == "pct"
                percent += int(tc_width.get(W + "w"))
                assert abs(percent / 5000 - sum(grid[:start]) / width) < 0.00011
            assert start == len(grid) and percent == 5000
    return tables


@pytest.mark.parametrize("kind, count", [("attestation", 8), ("progress", 11)])
def test_base_tables_share_edges_keep_column_ratios_and_do_not_change_the_template(kind, count):
    source = word.TEMPLATE_FILES[kind].read_bytes()
    entries = ET.fromstring(body_xml(source)).find(W + "body").findall(W + "tbl")
    data = body_xml(word.render_note_docx({}, note_type=kind))
    tables = verify_layout(data, count)
    for original, table in zip(entries, tables):
        old, new = grid_widths(original), grid_widths(table)
        assert len(new) == len(old)
        for a, b in zip(old, new):
            assert abs(a / sum(old) - b / sum(new)) <= 1 / sum(new)
    assert tables[-1].find(".//" + W + "keepNext") is not None
    assert word._align_note_tables(data) == data
    assert word.TEMPLATE_FILES[kind].read_bytes() == source


@pytest.mark.parametrize("option,variant,source", [
    (key, name, path)
    for key, options in (("neuro_variant", word.NEURO_TEMPLATE_FILES),
                         ("respiratory_variant", word.RESP_TEMPLATE_FILES),
                         ("cardiovascular_variant", word.CV_TEMPLATE_FILES),
                         ("fengi_variant", word.FENGI_TEMPLATE_FILES))
    for name, path in options.items()
])
def test_inserted_table_alignment_and_ratios(option, variant, source):
    tables = verify_layout(body_xml(word.render_note_docx({option: variant})), 12)
    original = ET.fromstring(body_xml(source.read_bytes())).find(W + "body").find(W + "tbl")
    first = next(original.iter(W + "t")).text
    selected, = [table for table in tables if next(table.iter(W + "t")).text == first]
    old, new = grid_widths(original), grid_widths(selected)
    assert len(old) == len(new)
    for a, b in zip(old, new):
        assert abs(a / sum(old) - b / sum(new)) <= 1 / sum(new)


def test_combined_note_with_two_cell_capd_row_and_ecls_pacing():
    note = dict(neuro_variant="none", neurobehavioral_monitoring=True, respiratory_variant="pc",
                cardiovascular_variant="art_cvl_ecls", cardiovascular_include_pacemaker=True,
                fengi_variant="under_2")
    data = body_xml(word.render_note_docx(note))
    tables = verify_layout(data, 15)
    neuro, = [table for table in tables if next(table.iter(W + "t")).text == "NEUROLOGY"]
    assert len(grid_widths(neuro)) == 2
    text = "".join(node.text or "" for node in ET.fromstring(data).iter(W + "t"))
    assert text.count("@FLOW(3040112221)@") == 1 and text.count("{ACKCVPACEMAKER:45347}") == 1
    assert word._align_note_tables(data) == data


@pytest.mark.parametrize("kind", ["progress", "attestation"])
def test_batch_export_uses_the_same_geometry(kind):
    state = {}
    sheet = new_sheet("P4101")
    sheet["fields"]["Diagnoses"] = "Synthetic sample"
    sheet["fields"]["Demographics / Weight"] = "Age: 3 years"
    assert create_note_batch(state, {"P4101": sheet}, authorize=lambda: True, settings={}, note_type=kind)
    with ZipFile(BytesIO(state[BATCH_KEY]["zip_bytes"])) as archive:
        name, = archive.namelist()
        data = body_xml(archive.read(name))
    verify_layout(data, 8 if kind == "attestation" else 15)


def test_nondefault_page_margins_are_respected():
    source = body_xml(word.TEMPLATE_FILES["attestation"].read_bytes())
    changed = source.replace(b'w:left="1440"', b'w:left="1800"').replace(b'w:gutter="0"', b'w:gutter="180"')
    verify_layout(word._align_note_tables(changed), 8, width=12420)
