"""Synthetic Q absolute reticulocyte count parsing, selection and output."""
from copy import deepcopy
from html import unescape
from io import BytesIO
import re
import unittest

from pypdf import PdfReader

from batching import available_handoffs
from cbc import cbc_cards, cbc_summary, parse_cbc, retic_summary, validate_cbc
from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement, import_sections
from models import fields_with_medications, new_sheet, new_vault, validate_sheet


MATRIX = ("Results from last 7 days\nLab\tUnits\t02/06/26\n0620\t02/05/26\n0800\n"
          "WBC AUTO\tK/uL\t7.0\t8.1\nHEMOGLOBIN\tg/dL\t9.5\t9.2\n"
          "NEUTROS ABS\tK/uL\t4.4\t4.1\n")
APPENDIX = "\nAbsolute Reticulocyte Count:\nLab Results\nComponent\tValue\tDate\n"
ROWS = ("\tRETICNUM\t122.1 (H)\t02/06/2026\n"
        "\tRETICNUM\t81.8\t02/03/2026\n"
        "\tRETICNUM\t91.9\t02/04/2026\n")
EXPECTED = "Absolute Reticulocyte Count: 91.9 → 122.1 (H) [2/6/2026]"


class TestRetics(unittest.TestCase):
    def parsed(self, source):
        result = parse_cbc(source)
        self.assertFalse(result.error, result.error)
        validate_cbc(result.data)
        return result.data

    def test_independent_dates_and_two_latest_preserve_cbc_and_raw_rows(self):
        data = self.parsed(MATRIX + APPENDIX + ROWS)
        before = deepcopy(data)
        self.assertEqual(retic_summary({'cbc': data}), EXPECTED)
        self.assertIn(EXPECTED, cbc_summary(data))
        self.assertEqual(len({r['column'] for r in data['rows']}), 5)
        self.assertEqual([r['date'] for r in data['rows'][-3:]],
                         ['02/06/2026', '02/03/2026', '02/04/2026'])
        cards = cbc_cards({}, data)
        self.assertEqual([c['rows']['HGB']['value'] for c in cards], ['9.5', '9.2'])
        self.assertEqual(cards[0]['rows']['ANC']['value'], '4.4 K/uL')
        self.assertNotIn('RETICNUM', str(cards))
        self.assertEqual(data, before)

    def test_only_one_or_no_included_results(self):
        data = self.parsed(APPENDIX + 'RETICNUM    0.0 (L)    02/04/26')
        self.assertEqual(retic_summary({'cbc': data}), 'Absolute Reticulocyte Count: 0.0 (L) [2/4/2026]')
        data['rows'][0]['include'] = False
        self.assertEqual(retic_summary({'cbc': data}), '')
        for source in (MATRIX, MATRIX + 'Absolute Reticulocyte Count:\nNo results found for: "RETICNUM"'):
            self.assertEqual(retic_summary({'cbc': self.parsed(source)}), '')
        self.assertEqual(retic_summary({'cbc': None}), '')

    def test_timed_results_and_date_only_ties(self):
        rows = 'RETICNUM\t3.1\t02/05/26 0745\nRETICNUM\t4.5\t02/05/26 12:05\n'
        self.assertIn('3.1 → 4.5', retic_summary({'cbc': self.parsed(APPENDIX + rows)}))
        untimed = re.sub(r' (0745|12:05)', '', rows)
        self.assertIn('4.5 → 3.1', retic_summary({'cbc': self.parsed(APPENDIX + untimed)}))

    def test_matrix_with_absolute_count_and_no_percentage_inference(self):
        data = self.parsed(MATRIX + "Absolute Reticulocyte Count\tK/uL\t19\t15\n"
                           "RETICNUM\t%\t7.5\t5\n")
        self.assertEqual(retic_summary({'cbc': data}), 'Absolute Reticulocyte Count: 15 K/uL → 19 K/uL [2/6/2026]')

    def test_aliases_in_one_column_do_not_create_a_false_trend(self):
        source = MATRIX + "Absolute Reticulocyte Count\tK/uL\t19\t--\nRETICNUM\tK/uL\t19\t--\n"
        self.assertEqual(retic_summary({'cbc': self.parsed(source)}), 'Absolute Reticulocyte Count: 19 K/uL [2/6/2026]')
        self.assertEqual(retic_summary({'cbc': self.parsed(source.replace('19', '22', 1))}), '')

    def test_invalid_rows_do_not_replace_valid_counts_or_use_other_cbc_dates(self):
        source = (MATRIX + APPENDIX + "RETICNUM\t25.8 K/uL\t02/01/2026\n"
                  "RETICNUM\t2.3%\t02/06/2026\nRETICNUM\t29\t02/30/2026\n"
                  "RETICNUM\t31\nRETICNUM\tPending\t02/05/26\n"
                  "RETICPCT\t7.4\t02/06/26\nRETICULOCYTE PANEL\n")
        data = self.parsed(source)
        self.assertEqual(retic_summary({'cbc': data}), 'Absolute Reticulocyte Count: 25.8 K/uL [2/1/2026]')

    def test_omitted_q_hides_stale_trend(self):
        data = self.parsed(MATRIX + APPENDIX + ROWS)
        sheet = {'cbc': data, 'import_warnings': {'q': [{'action': 'not_updated'}]}}
        self.assertEqual(retic_summary(sheet), '')

    def test_retic_only_q_counts_as_content_and_clears_on_no_result(self):
        vault = new_vault()
        source = "qqqqqqqq" + APPENDIX + ROWS + "qqqqqqqq"
        result = import_sections(new_sheet('P4102'), source, vault['settings'])
        self.assertFalse(result.errors, result.errors)
        self.assertEqual(retic_summary(result.sheet), EXPECTED)
        self.assertIn('P4102', available_handoffs(vault, {'P4102': result.sheet}))
        empty = 'qqqqqqqq\nAbsolute Reticulocyte Count:\nNo results found for: "RETICNUM"\nqqqqqqqq'
        cleared = import_sections(result.sheet, empty, vault['settings'])
        self.assertFalse(cleared.errors, cleared.errors)
        self.assertEqual(retic_summary(cleared.sheet), '')

    def test_q_overrides_a_legacy_g_count_without_repeating_the_assay(self):
        vault = new_vault()
        source = "gggggggg\nLABS:\nRETICNUM\t40.5\t02/05/26\ngggggggg\n"
        original = import_replacement("P4102", source, vault["settings"])
        self.assertIn("RETICNUM: 40.5", fields_with_medications(original.sheet)["Lab Results / Trends"])
        source += "qqqqqqqq" + APPENDIX + "RETICPCT\t3.8\t02/06/26\n" + ROWS + "qqqqqqqq"
        updated = import_replacement("P4102", source, vault["settings"])
        self.assertFalse(updated.errors, updated.errors)
        fields = fields_with_medications(updated.sheet)
        self.assertIn(EXPECTED, fields["Hematology"])
        self.assertNotIn("RETICNUM", fields["Lab Results / Trends"])
        self.assertNotIn("3.8", fields["Hematology"])

    def test_replacement_and_exports_with_unrelated_cbc_warning(self):
        source = ("aaaaaaaa\nDiagnoses:\n1. Example\naaaaaaaa\nqqqqqqqq\n"
                  + MATRIX.replace('7.0', '7.0 | 7.0') + APPENDIX + ROWS + "qqqqqqqq")
        result = import_replacement('P4102', source, new_vault()['settings'])
        self.assertFalse(result.errors, result.errors)
        sheet = result.sheet
        validate_sheet(sheet)
        self.assertIn('q', sheet['import_warnings'])
        fields = fields_with_medications(sheet)
        self.assertIn(EXPECTED, fields['Hematology'])
        self.assertNotIn('Reticulocyte', fields['Lab Results / Trends'])
        plain = unescape(re.sub('<[^>]*>', '', handoff_html(sheet)))
        pdf = PdfReader(BytesIO(handoff_pdf(sheet))).pages[0].extract_text()
        for output in (handoff_text(sheet), plain, pdf):
            text = ' '.join(output.split())
            self.assertEqual(text.count(EXPECTED), 1)
            self.assertNotIn('81.8', text)
