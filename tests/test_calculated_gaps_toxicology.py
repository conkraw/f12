"""Synthetic paired-gap calculations and conditional toxicology displays."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

import fitz
import pytest

from exports import handoff_html, handoff_pdf, handoff_text
from lab_calculations import anion_gap, osmolal_gap, toxicology_component
from lab_layout import horizontal_card_markup, laboratory_html
from lab_windows import laboratory_data
from labs import labs_text, parse_labs, result_cards, validate_labs
from models import new_sheet, validate_sheet

NOW = datetime(2026, 11, 30, 12, tzinfo=ZoneInfo('America/New_York'))
STAMP = '11/30/2026 08:00'
BASE = [('NA', '140 mmol/L'), ('CL', '104 mmol/L'), ('CO2', '18 mmol/L'),
        ('GLUCOSE', '90 mg/dL'), ('BUN', '14 mg/dL'),
        ('OSMOLALITY', '310 mOsm/kg'), ('ETHANOL', '46 mg/dL'),
        ('ACETAMINOPHEN', '<5 ug/mL'), ('SALICYLATE', '<2 mg/dL')]


def sheet(values=BASE, date=STAMP, diagnosis='Acetaminophen overdose'):
    result = new_sheet('P4102')
    result['fields']['Diagnoses'] = diagnosis
    parsed = parse_labs('\n'.join(f'{key}\t{value}\t{date}' for key, value in values))
    assert not parsed.error, parsed.error
    result['labs'] = parsed.data
    return result


def cards(source):
    return result_cards(laboratory_data(source, NOW))


def bmp(source):
    return next(card for card in cards(source) if card['kind'] == 'bmp')


def tox(source):
    return next(card for card in cards(source) if card['kind'] == 'toxicology')


def change(source, key, field, value):
    next(row for row in source['labs']['rows'] if row['component'] == key)[field] = value


def test_paired_gap_math_and_source_immutability():
    source = sheet()
    before = deepcopy(source)
    assert bmp(source)['anion_gap']['value'] == '18'
    gap = tox(source)['rows']['OSMOLAL_GAP']
    assert gap['value'] == '10 mOsm/kg'
    assert gap['status'] == 'calculated'
    assert 'ethanol/4.6' in gap['formula']
    assert not gap['note']
    validate_sheet(source)
    validate_labs(source['labs'])
    assert source == before


def test_ordinary_unitless_epic_results_and_unambiguous_date_only_are_disclosed():
    source = sheet([(key, value.split()[0]) for key, value in BASE[:7]], date='11/30/2026')
    gap = tox(source)['rows']['OSMOLAL_GAP']
    assert gap['value'] == '10 mOsm/kg'
    assert gap['precision'] == 'date'
    assert 'Date-only pairing' in gap['note'] and 'US units assumed' in gap['note']
    assert bmp(source)['anion_gap']['value'] == '18'
    assert 'Date-only pairing' in bmp(source)['anion_gap']['note']


def test_bmp_annotations_stay_internal_in_ui_and_all_handoff_exports():
    source = sheet([(key, value.split()[0]) for key, value in BASE[:5]],
                   date='11/30/2026', diagnosis='Pneumonia')
    before = deepcopy(source)
    card = bmp(source)
    assert card['anion_gap']['value'] == '18'
    assert card['anion_gap']['precision'] == 'date'
    assert 'Date-only pairing' in card['anion_gap']['note']
    assert 'US units assumed' in card['anion_gap']['note']
    with fitz.open(stream=handoff_pdf(source, printed_at=NOW), filetype='pdf') as document:
        pdf_text = '\n'.join(page.get_text() for page in document)
    outputs = (
        laboratory_html(laboratory_data(source, NOW)),
        horizontal_card_markup(card),
        handoff_text(source, printed_at=NOW),
        handoff_html(source, printed_at=NOW),
        pdf_text,
    )
    for output in outputs:
        assert 'Anion gap' in output
        assert '18' in output
        assert 'Date-only pairing' not in output
        assert 'US units assumed' not in output
    assert source == before


@pytest.mark.parametrize('key', ['NA', 'CL', 'CO2'])
def test_missing_anion_component_does_not_calculate(key):
    source = sheet([(name, value) for name, value in BASE if name != key])
    assert bmp(source)['anion_gap']['value'] == 'unavailable'


def test_conflicting_date_only_measurements_are_not_paired():
    source = sheet(date='11/30/2026')
    duplicate = parse_labs('NA\t138 mmol/L\t11/30/2026').data['rows'][0]
    source['labs']['rows'].append(duplicate)
    assert bmp(source)['anion_gap']['value'] == 'unavailable'
    assert tox(source)['rows']['OSMOLAL_GAP']['status'] == 'unavailable'


def test_matching_time_works_with_other_draws_same_day():
    source = sheet()
    source['labs']['rows'] += parse_labs('NA\t138 mmol/L\t11/30/2026 06:00').data['rows']
    assert bmp(source)['anion_gap']['value'] == '18'
    assert tox(source)['rows']['OSMOLAL_GAP']['value'] == '10 mOsm/kg'


@pytest.mark.parametrize('key', ['NA', 'GLUCOSE', 'BUN', 'OSMOLALITY'])
def test_known_time_mismatch_blocks_osmolal_pairing(key):
    source = sheet()
    change(source, key, 'date', '11/30/2026 09:00')
    assert tox(source)['rows']['OSMOLAL_GAP']['status'] == 'unavailable'


def test_ethanol_time_mismatch_is_explicitly_uncorrected_not_zero():
    source = sheet()
    change(source, 'ETHANOL', 'date', '11/30/2026 09:00')
    gap = tox(source)['rows']['OSMOLAL_GAP']
    assert gap['value'] == '20 mOsm/kg'
    assert gap['component'] == 'Osmolal gap (EtOH uncorrected)'
    assert gap['status'] == 'uncorrected'


def test_censored_ethanol_yields_interval_not_falsely_exact_number():
    source = sheet()
    change(source, 'ETHANOL', 'value', '<10 mg/dL')
    gap = tox(source)['rows']['OSMOLAL_GAP']
    assert gap['value'] == '17.8 to 20 mOsm/kg'
    assert gap['status'] == 'interval'
    assert 'reporting limit' in gap['note']
    assert tox(source)['rows']['ETHANOL']['value'] == '<10 mg/dL'


@pytest.mark.parametrize('value,expected', [('460 mg/L', '10 mOsm/kg'), ('0.46 g/L', '10 mOsm/kg'),
                                          ('0.046 g/dL', '10 mOsm/kg'), ('9.985 mmol/L', '10 mOsm/kg')])
def test_ethanol_units_normalize(value, expected):
    source = sheet()
    change(source, 'ETHANOL', 'value', value)
    assert tox(source)['rows']['OSMOLAL_GAP']['value'] == expected


def test_si_glucose_and_urea_and_negative_gaps():
    source = sheet([(name, value) for name, value in BASE if name != 'BUN'] + [('UREA', '5 mmol/L')])
    change(source, 'GLUCOSE', 'value', '5 mmol/L')
    change(source, 'OSMOLALITY', 'value', '295 mOsm/kg')
    assert tox(source)['rows']['OSMOLAL_GAP']['value'] == '-5 mOsm/kg'


def test_urea_mass_is_not_mistaken_for_bun_mass():
    source = sheet([(name, value) for name, value in BASE if name != 'BUN'] + [('UREA', '30.03 mg/dL')])
    assert tox(source)['rows']['OSMOLAL_GAP']['value'] == '10 mOsm/kg'


def test_old_bun_does_not_block_current_paired_urea():
    source = sheet([(name, value) for name, value in BASE if name != 'BUN'] + [('UREA', '5 mmol/L')])
    source['labs']['rows'] += parse_labs('BUN\t20 mg/dL\t11/29/2026 08:00').data['rows']
    assert tox(source)['rows']['OSMOLAL_GAP']['value'] == '10 mOsm/kg'


@pytest.mark.parametrize('label', ['OSMOLALITY, URINE', 'URINE OSMOLALITY', 'CALCULATED OSMOLALITY',
                                  'OSMOLALITY, CALCULATED', 'SALICYLATE, URINE', 'ETHANOL, URINE'])
def test_urine_and_calculated_assays_are_not_used(label):
    assert not toxicology_component(label)


def test_measured_osmolality_is_required():
    source = sheet([(name, value) for name, value in BASE if name != 'OSMOLALITY'] + [('URINE OSMOLALITY', '500 mOsm/kg')])
    card = tox(source)
    assert card['rows']['OSMOLALITY']['value'] == 'NOT TESTED'
    assert card['rows']['OSMOLAL_GAP']['status'] == 'unavailable'


def test_pending_missing_and_censored_tests_preserve_distinct_meanings():
    source = sheet([(name, value) for name, value in BASE if name not in {'ETHANOL', 'SALICYLATE'}])
    source['labs']['rows'] += parse_labs('SALICYLATE Pending 11/30/2026 08:00').data['rows']
    card = tox(source)
    assert card['rows']['SALICYLATE']['value'] == 'Pending'
    assert card['rows']['ETHANOL']['value'] == 'NOT TESTED'
    assert card['rows']['ACETAMINOPHEN']['value'] == '<5 ug/mL'
    assert card['rows']['OSMOLAL_GAP']['status'] == 'uncorrected'
    html = laboratory_html(laboratory_data(source, NOW))
    assert '<b>NOT TESTED</b>' in html and 'Pending' in html


@pytest.mark.parametrize('alias,key', [('TYLENOL', 'ACETAMINOPHEN'), ('APAP', 'ACETAMINOPHEN'),
                                      ('ACTMNPHEN', 'ACETAMINOPHEN'),
                                      ('ASPIRIN', 'SALICYLATE'), ('ASA', 'SALICYLATE'),
                                      ('ETOH', 'ETHANOL'), ('SERUM OSMOLALITY', 'OSMOLALITY')])
def test_aliases_and_tabless_status_rows(alias, key):
    parsed = parse_labs(f'{alias} Pending 11/30/2026 08:00')
    assert not parsed.error
    assert toxicology_component(parsed.data['rows'][0]['component']) == key


@pytest.mark.parametrize('label', ['OSMOLALITY URINE', 'OSMOLALITY CALCULATED',
                                  'ETHANOL URINE', 'SALICYLATE URINE'])
def test_qualified_pending_assay_is_not_absorbed_by_shorter_serum_alias(label):
    parsed = parse_labs(f'{label} Pending 11/30/2026')
    assert parsed.error
    assert not parsed.data['rows']
    # Explicit columns remain source-faithful even for unsupported assays.
    parsed = parse_labs(f'{label}\tPending\t11/30/2026')
    assert not parsed.error
    assert parsed.data['rows'][0]['component'] == label
    assert not toxicology_component(parsed.data['rows'][0]['component'])


def test_toxicology_section_requires_relevant_diagnosis_and_does_not_duplicate():
    source = sheet(diagnosis='Pneumonia')
    assert all(card['kind'] != 'toxicology' for card in cards(source))
    source['fields']['Diagnoses'] = 'T39.1X1A'
    rendered = laboratory_html(laboratory_data(source, NOW))
    assert rendered.count('<b>Toxicology') == 1
    assert rendered.count('<b>Acetaminophen:</b>') == 1
    assert 'Other labs' not in rendered


def test_latest_two_levels_trend_without_feeding_display_text_into_gap_calculation():
    aliases = {'ACETAMINOPHEN': 'ACTMNPHEN', 'SALICYLATE': 'ASA'}
    source = sheet([(aliases.get(key, key), value) for key, value in BASE])
    source['labs']['rows'] += parse_labs(
        'Component\tValue\tDate\n'
        'OSMOLALITY\t320 mOsm/kg\t11/30/2026 07:00\n'
        'ACTMNPHEN\t100 ug/mL\t11/30/2026 07:00\n'
        'ASA\t60 mg/dL\t11/30/2026 07:00\n'
        'Component\tValue\tDate\n'
        'OSMOLALITY\t330 mOsm/kg\t11/30/2026 06:00\n'
        'ACTMNPHEN\t150 ug/mL\t11/30/2026 06:00\n'
        'ASA\t80 mg/dL\t11/30/2026 06:00'
    ).data['rows']
    before = deepcopy(source)
    card = tox(source)
    assert card['rows']['OSMOLALITY']['value'] == '320 mOsm/kg -> 310 mOsm/kg'
    assert card['rows']['ACETAMINOPHEN']['value'] == '100 ug/mL -> <5 ug/mL'
    assert card['rows']['SALICYLATE']['value'] == '60 mg/dL -> <2 mg/dL'
    assert card['rows']['OSMOLALITY']['trend_dates'] == ['11/30/2026 07:00', STAMP]
    assert card['rows']['OSMOLAL_GAP']['value'] == '10 mOsm/kg'
    assert card['rows']['OSMOLAL_GAP']['date'] == STAMP
    markup = horizontal_card_markup(card)
    assert '<b>Toxicology</b>' in markup
    assert '<b>Toxicology [' not in markup
    assert '[11/30/26 08:00]' in markup
    assert '07:00' not in markup
    assert source == before


def test_date_only_trend_keeps_epic_source_order_and_gap_ambiguity():
    source = sheet(date='11/30/2026')
    source['labs']['rows'] += parse_labs('OSMOLALITY\t320 mOsm/kg\t11/30/2026').data['rows']
    card = tox(source)
    assert card['rows']['OSMOLALITY']['value'] == '320 mOsm/kg -> 310 mOsm/kg'
    assert card['rows']['OSMOLAL_GAP']['status'] == 'unavailable'


def test_cross_day_trend_retains_both_dates_and_skips_exact_alias_duplicates():
    source = sheet()
    source['labs']['rows'] += parse_labs(
        'APAP\t<5 ug/mL\t11/30/2026 08:00\n'
        'ACTMNPHEN\t100 ug/mL\t11/28/2026 06:00'
    ).data['rows']
    card = tox(source)
    assert card['rows']['ACETAMINOPHEN']['value'] == '100 ug/mL -> <5 ug/mL'
    assert '[11/28/26 06:00 -&gt; 11/30/26 08:00]' in horizontal_card_markup(card)
    assert '[11/28/2026 06:00 -> 11/30/2026 08:00]' in labs_text(laboratory_data(source, NOW))


def test_latest_pending_remains_visible_and_is_not_replaced_by_older_trend():
    source = sheet()
    source['labs']['rows'] += parse_labs(
        'OSMOLALITY Pending 11/30/2026 09:00\n'
        'ACTMNPHEN Pending 11/30/2026 09:00\n'
        'ASA\tPending\t11/30/2026 07:00\n'
        'ASA\t60 mg/dL\t11/30/2026 06:00'
    ).data['rows']
    card = tox(source)
    assert card['rows']['OSMOLALITY']['value'] == 'Pending'
    assert card['rows']['ACETAMINOPHEN']['value'] == 'Pending'
    assert card['rows']['OSMOLAL_GAP']['status'] == 'unavailable'
    assert card['rows']['SALICYLATE']['value'] == '60 mg/dL -> <2 mg/dL'


def test_trends_respect_hidden_future_and_failed_import_rows():
    source = sheet()
    source['labs']['rows'] += parse_labs(
        'ACTMNPHEN\t100 ug/mL\t11/30/2026 06:00\n'
        'ACTMNPHEN\t200 ug/mL\t12/01/2026 06:00\n'
        'ASA\t60 mg/dL\t11/30/2026 06:00'
    ).data['rows']
    source['labs']['rows'][-1]['include'] = False
    card = tox(source)
    assert card['rows']['ACETAMINOPHEN']['value'] == '100 ug/mL -> <5 ug/mL'
    assert card['rows']['SALICYLATE']['value'] == '<2 mg/dL'
    source['import_warnings']['g'] = []
    assert all(row['value'] == 'Unavailable' for row in tox(source)['rows'].values())


def test_no_results_source_message_does_not_create_a_level_or_arrow():
    source = sheet(values=[])
    source['labs'] = parse_labs('No results found for: "OSMOLALITY", "ASA", "ACTMNPHEN"').data
    card = tox(source)
    for key in ('OSMOLALITY', 'SALICYLATE', 'ACETAMINOPHEN'):
        assert card['rows'][key]['value'] == 'NOT TESTED'
        assert not card['rows'][key].get('trend_dates')


def test_endocrine_selection_and_other_panels_are_preserved():
    source = sheet()
    source['labs']['rows'] += parse_labs('TSH\t2.0\t10/15/2026\nFree T4\t1.1\t10/15/2026\nCORT\t8.0\t10/15/2026\nTSH\tPending\t11/30/2026').data['rows']
    text = labs_text(laboratory_data(source, NOW))
    assert 'TSH: 2.0 [10/15/2026]' in text
    assert 'Free T4: 1.1 [10/15/2026]' in text
    assert 'Cortisol: 8.0 [10/15/2026]' in text
    assert 'TSH: Pending' not in text


def test_failed_import_and_future_rows_do_not_create_current_calculations():
    source = sheet()
    source['import_warnings']['g'] = []
    assert bmp(source)['anion_gap']['status'] == 'unavailable'
    assert tox(source)['rows']['ETHANOL']['value'] == 'Unavailable'
    source = sheet(date='12/01/2026 08:00')
    assert bmp(source)['anion_gap']['status'] == 'unavailable'
    assert tox(source)['rows']['OSMOLAL_GAP']['status'] == 'unavailable'
    assert tox(source)['rows']['ETHANOL']['value'] == 'Unavailable'


def test_gap_present_in_real_text_html_and_pdf_exports():
    source = sheet()
    text = handoff_text(source, printed_at=NOW)
    html = handoff_html(source, printed_at=NOW)
    pdf = handoff_pdf(source, printed_at=NOW)
    document = fitz.open(stream=pdf, filetype='pdf')
    pdf_text = '\n'.join(page.get_text() for page in document)
    assert 'Anion gap: 18' in text and 'Osmolal gap: 10 mOsm/kg' in text
    assert 'Anion gap' in html and 'Toxicology' in html
    assert 'Anion gap: 18' in pdf_text and 'Osmolal gap: 10 mOsm/kg' in pdf_text
    assert len(document) == 1
    for page in document:
        for block in page.get_text('blocks'):
            assert 0 <= block[0] < block[2] <= page.rect.width
            assert 0 <= block[1] < block[3] <= page.rect.height
