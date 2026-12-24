"""Source-faithful Epic lab rows and dated per-component result slots.

The paste has no specimen IDs and often no collection times. A tree is never
claimed to be a same-draw panel. Same-date ties retain the supplied row order.
Source rows remain unchanged. Calculated gaps use separately checked pairing,
with date-only pairing and conventional-unit assumptions retained in metadata.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
import re
import uuid

CBC = ('WBC', 'HGB', 'HCT', 'PLT', 'MCV', 'NEUTROABS', 'LYMPHSABS')
BMP = ('NA', 'K', 'CL', 'CO2', 'BUN', 'CREATININE', 'GLUCOSE', 'CALCIUM', 'MG', 'PHOS')
HEPATIC = ('AST', 'ALT', 'ALKPHOS', 'BILITOT', 'BILIDIR', 'ALBUMIN', 'PROTEIN')
COAG = ('PT', 'INR', 'PTT', 'FIB', 'HEPLMW', 'ANTI-XA')
ARTERIAL = ('PHA', 'PCO2A', 'PO2ART', 'HCO3A', 'BEART', 'O2SATA')
VENOUS = ('PHV', 'PCO2V', 'PO2VEN', 'HCO3V', 'BEV', 'O2SATV')
CAPILLARY = ('PHC', 'PCO2C', 'PO2CAP', 'HCO3C', 'BEC')
INFLAMMATORY = ('CRP', 'PROCAL', 'ESR')
ENDOCRINE = ('TSH', 'FREET4', 'CORTISOL')
CARDIAC_TREND_LABELS = {'NTPROBNP': 'NT-proBNP', 'TNT5': 'Troponin T'}
LEVEL_ASSAYS = ENDOCRINE + tuple(CARDIAC_TREND_LABELS)
ENDOCRINE_LABELS = {'TSH': 'TSH', 'FREET4': 'Free T4', 'CORTISOL': 'Cortisol'}
MRSA_COMPONENTS = frozenset(('MRSADNA', 'MRSANPADM'))
PANELS = {'CBC': CBC, 'BMP': BMP, 'Hepatic': HEPATIC, 'Coagulation': COAG,
          'Arterial gas': ARTERIAL, 'Venous gas': VENOUS,
          'Capillary gas': CAPILLARY, 'Inflammatory': INFLAMMATORY}
PANEL_HEADINGS = {
    'complete blood count': 'CBC', 'cbc': 'CBC',
    'basic metabolic panel': 'BMP', 'bmp': 'BMP',
    'hepatic function panel': 'Hepatic', 'liver function panel': 'Hepatic',
    'coagulation profile': 'Coagulation', 'coagulation': 'Coagulation',
    'blood gas': 'Blood gas', 'blood gases': 'Blood gas',
    'inflammatory markers': 'Inflammatory', 'lactic acid': 'Lactate',
    'lactate': 'Lactate', 'other labs': 'Other labs',
}
ALIASES = {
    'MRSADNA:': 'MRSADNA', 'MRSANPADM:': 'MRSANPADM',
    'HEMOGLOBIN': 'HGB', 'HB': 'HGB', 'HEMATOCRIT': 'HCT', 'PLATELETS': 'PLT',
    'SODIUM': 'NA', 'POTASSIUM': 'K', 'CHLORIDE': 'CL', 'BICARBONATE': 'CO2',
    'CARBON DIOXIDE': 'CO2', 'CREAT': 'CREATININE', 'CR': 'CREATININE',
    'GLU': 'GLUCOSE', 'GLUC': 'GLUCOSE', 'CA': 'CALCIUM',
    'MAGNESIUM': 'MG', 'PHOSPHORUS': 'PHOS', 'PHOSPHATE': 'PHOS',
    'ANTI XA': 'ANTI-XA', 'ANTI_XA': 'ANTI-XA',
    'C-REACTIVE PROTEIN': 'CRP', 'C REACTIVE PROTEIN': 'CRP',
    'ALB': 'ALBUMIN', 'TOTAL PROTEIN': 'PROTEIN', 'TP': 'PROTEIN',
    'ALK PHOS': 'ALKPHOS', 'ALKALINE PHOSPHATASE': 'ALKPHOS',
    'TBILI': 'BILITOT', 'TOTAL BILIRUBIN': 'BILITOT',
    'DIRECT BILIRUBIN': 'BILIDIR', 'DBILI': 'BILIDIR',
    'APTT': 'PTT', 'FIBRINOGEN': 'FIB', 'PROCALCITONIN': 'PROCAL',
    'VANCOMYCIN TROUGH': 'VANCOTROUGH', 'VANCOMYCIN, TROUGH': 'VANCOTROUGH',
    'VANCO TROUGH': 'VANCOTROUGH', 'VANCOMYCIN TROUGH LEVEL': 'VANCOTROUGH',
    'THEOPHYLLINE': 'THEOPH', 'THEOPHYLLINE LEVEL': 'THEOPH',
    'TRIGLYCERIDES': 'TRIG', 'TRIGLYCERIDE': 'TRIG',
    'DIG': 'DIGOXIN', 'DIGOXIN LEVEL': 'DIGOXIN',
    'DIGOXIN, SERUM': 'DIGOXIN', 'DIGOXIN (SERUM)': 'DIGOXIN',
    'DIGOXIN, PLASMA': 'DIGOXIN', 'DIGOXIN, SERUM/PLASMA': 'DIGOXIN',
    'PHART': 'PHA', 'PHARTERIAL': 'PHA', 'PCO2ART': 'PCO2A',
    'PO2A': 'PO2ART', 'HCO3ART': 'HCO3A', 'BICARBART': 'HCO3A',
    'PHVEN': 'PHV', 'PCO2VEN': 'PCO2V', 'PO2V': 'PO2VEN',
    'HCO3VEN': 'HCO3V', 'BICARBVEN': 'HCO3V',
    'LACTIC ACID': 'LACTATE', 'LACTICACID': 'LACTATE', 'LACT': 'LACTATE',
    'LACTIC': 'LACTATE', 'LACTIC ACID, PLASMA': 'LACTATE',
    'LACTATEART': 'LACTATE ARTERIAL', 'LACTATE ART': 'LACTATE ARTERIAL',
    'LACTATEVEN': 'LACTATE VENOUS', 'LACTATE VEN': 'LACTATE VENOUS',
    'THYROID STIMULATING HORMONE': 'TSH',
    'THYROID-STIMULATING HORMONE': 'TSH',
    'FREE T4': 'FREET4', 'T4 FREE': 'FREET4', 'FT4': 'FREET4',
    'T4, FREE': 'FREET4', 'T4FREE': 'FREET4',
    'CORT': 'CORTISOL',
    'NT-PROBNP': 'NTPROBNP', 'NT PROBNP': 'NTPROBNP', 'NT PRO BNP': 'NTPROBNP',
    'NT-PRO BNP': 'NTPROBNP', 'NT-PRO-BNP': 'NTPROBNP', 'NT PRO-BNP': 'NTPROBNP',
    'PROBNP': 'NTPROBNP', 'PRO-BNP': 'NTPROBNP', 'PRO BNP': 'NTPROBNP',
    'N-TERMINAL PROBNP': 'NTPROBNP', 'N-TERMINAL PRO BNP': 'NTPROBNP',
}
_LEVEL_NAMES = set(LEVEL_ASSAYS) | {name for name, key in ALIASES.items() if key in LEVEL_ASSAYS}
_LEVEL_ROW = re.compile(
    r'^(' + '|'.join(re.escape(name).replace(r'\ ', r'\s+')
                     for name in sorted(_LEVEL_NAMES, key=len, reverse=True))
    + r')(?:\s*:\s*|\s+)(.+)$', re.I,
)
_LEVEL_STATUS = re.compile(
    r'^(?:pending|cancelled|canceled|hemolyzed|haemolysed|rejected|invalid|'
    r'unavailable|insufficient|qns|unable|unknown|unk|none|n/a|not\s+\w+|'
    r'no\s+results?|see\s+(?:comment|note))\b|^[-]+$', re.I,
)
DATE_TAIL = re.compile(r'(?P<date>\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})(?:\s+(?:\d{1,2}:\d{2}(?::\d{2})?|\d{4})(?:\s*[APap][Mm])?)?)\s*$')
DATE_FORMATS = ('%m/%d/%Y', '%m/%d/%y')
MAX_ROWS = 2000


def canonical(component: str) -> str:
    key = re.sub(r'\s+', ' ', component.strip()).upper()
    return ALIASES.get(key, key)


def is_numeric_level(value: str) -> bool:
    """Recognize a measured level, retaining status-only records for editing.

    A single numeric measurement may retain supplied units and flags before
    or after those units. Unusable-result messages are excluded. This does
    not interpret the value, supply units, or establish a diagnosis.
    """
    text = str(value).strip()
    if re.search(r'\b(?:pending|cancelled|canceled|hemolyzed|haemolysed|rejected|'
                 r'invalid|unavailable|insufficient|qns|unable|not\s+(?:done|performed|available)|'
                 r'no\s+result|see\s+(?:comment|note))\b', text, re.I):
        return False
    return bool(re.fullmatch(
        r'[<>≤≥]?\s*[+-]?(?:\d[\d,]*(?:\.\d*)?|\.\d+)'
        r'(?:\s*(?:\*|\((?:H|L|HH|LL|A|C|CRIT|HIGH|LOW)\)))*'
        r'(?:\s*(?:[A-Za-zµμ%]+(?:\s*/\s*[A-Za-zµμ0-9^]+)?))?'
        r'(?:\s*(?:\*|\((?:H|L|HH|LL|A|C|CRIT|HIGH|LOW)\)))*',
        text, re.I))


# Existing callers may still use the original endocrine-only helper name.
is_numeric_endocrine = is_numeric_level


def is_lactate(component: str) -> bool:
    key = canonical(component)
    return key in ('LACWB', 'LAC') or bool(re.fullmatch(r'(?:LACTATE|LACTIC(?: ACID)?)(?:[ _,-]+(?:ARTERIAL|VENOUS|PLASMA|BLOOD|WHOLE BLOOD|POC))*', key))


def date_parts(value: str) -> tuple[datetime, bool]:
    text = value.strip()
    for base in DATE_FORMATS:
        for timepart in ('', ' %H:%M', ' %H:%M:%S', ' %H%M', ' %I:%M %p', ' %I:%M%p'):
            try:
                return datetime.strptime(text, base + timepart), bool(timepart)
            except ValueError:
                pass
    raise ValueError('A laboratory date could not be read. Use the date from the source, with an optional collection time.')


def short_date(value: str) -> str:
    dt, timed = date_parts(value)
    return dt.strftime('%m/%d/%y %H:%M' if timed else '%m/%d/%y')


def empty_labs() -> dict:
    return {'rows': [], 'notes': []}


def validate_labs(data: dict) -> None:
    if not isinstance(data, dict) or set(data) != {'rows', 'notes'}:
        raise ValueError('The laboratory snapshot has an invalid structure.')
    if not isinstance(data['rows'], list) or len(data['rows']) > MAX_ROWS:
        raise ValueError('The laboratory list is invalid or too large.')
    ids = set()
    for row in data['rows']:
        if not isinstance(row, dict) or set(row) != {'id', 'component', 'value', 'date', 'panel', 'include'}:
            raise ValueError('A laboratory row has an invalid structure.')
        if not isinstance(row['id'], str) or not re.fullmatch(r'[0-9a-f]{32}', row['id']) or row['id'] in ids:
            raise ValueError('Laboratory row identifiers must be unique.')
        ids.add(row['id'])
        for key, limit in (('component', 120), ('value', 1000), ('date', 80), ('panel', 120)):
            if not isinstance(row[key], str) or not row[key].strip() or len(row[key]) > limit or '\n' in row[key] or '\r' in row[key]:
                raise ValueError('A laboratory field is empty or invalid.')
        date_parts(row['date'])
        if not isinstance(row['include'], bool):
            raise ValueError('A laboratory inclusion setting is invalid.')
    if not isinstance(data['notes'], list) or len(data['notes']) > 100 or any(not isinstance(x, str) or len(x) > 1000 for x in data['notes']):
        raise ValueError('The laboratory source notes are invalid.')


def panel_for(component: str, source_panel: str = 'Other labs') -> str:
    from aed_levels import aed_component
    from lysis_labs import lysis_component
    key = canonical(component)
    if lysis_component(component):
        return 'Lysis Labs'
    if aed_component(component):
        return 'AED Drug Levels'
    if is_lactate(component):
        return 'Lactate'
    if key == 'VANCOTROUGH':
        return 'ID drug levels'
    if key == 'THEOPH':
        return 'Respiratory drug levels'
    if key in ENDOCRINE:
        return 'Other labs'
    for group, components in PANELS.items():
        if key in components:
            return group
    return source_panel


@dataclass
class LabResult:
    data: dict = field(default_factory=empty_labs)
    issues: list[str] = field(default_factory=list)
    error: str = ''


def parse_labs(block: str) -> LabResult:
    from lab_calculations import toxicology_row_match
    out = LabResult()
    group = 'Other labs'
    for number, raw in enumerate(block.replace('\r\n', '\n').replace('\r', '\n').splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        low = re.sub(r'\s+', ' ', line.rstrip(':')).casefold()
        if low in ('labs', 'lab results') or re.fullmatch(r'component\s+value\s+date(?:/time)?', low):
            continue
        if low in PANEL_HEADINGS:
            group = PANEL_HEADINGS[low]
            continue
        if low.startswith(('no results found', 'no labs', 'no laboratory results')) or low == 'none':
            out.data['notes'].append(line)
            continue
        if line.endswith(':') and '\t' not in line and len(line) <= 120:
            group = line[:-1].strip()
            continue
        cols = [c.strip() for c in raw.split('\t')]
        while cols and not cols[0]:
            cols.pop(0)
        while cols and not cols[-1]:
            cols.pop()
        if len(cols) == 3:
            component, value, date = cols
        else:
            # Copy/paste may replace tabs. The date tail and a numeric result
            # boundary allow deterministic parsing without medication-like guessing.
            # Exact assay names allow pending levels to remain editable
            # without treating a status as a measurement.
            tail = DATE_TAIL.search(line)
            body = line[:tail.start()].rstrip() if tail else ''
            level = _LEVEL_ROW.match(body)
            if level and not (is_numeric_level(level.group(2)) or _LEVEL_STATUS.match(level.group(2))):
                level = None  # Do not absorb a different assay such as TSH receptor antibody.
            match = (re.match(r'^(MRSADNA|MRSANPADM)(?:\s*:\s*|\s+)(.+)$', body, re.I)
                     or level
                     or toxicology_row_match(body)
                     or re.match(r'^(.*?)\s+([<>≤≥]?\s*[-+]?\d.*)$', body)) if tail else None
            if not match:
                out.error = f'Lab block line {number} could not be separated into component, value and date. Nothing was imported.'
                return out
            component, value, date = match.group(1), match.group(2), tail.group('date')
        try:
            date_parts(date)
            if not component or not value:
                raise ValueError
            row = {'id': uuid.uuid4().hex, 'component': component, 'value': value,
                   'date': date, 'panel': panel_for(component, group), 'include': True}
            out.data['rows'].append(row)
        except ValueError:
            out.error = f'Lab block line {number} has a missing value or unrecognized date. Nothing was imported.'
            return out
    try:
        validate_labs(out.data)
    except ValueError as exc:
        out.error = str(exc)
        return out
    if out.data['rows']:
        out.issues.append('Lab trees show latest/preceding results per component, not verified same-draw panels. Same-date results without times keep the order supplied by Epic.')
    return out


def ordered_components(data: dict) -> dict[str, list[dict]]:
    """Latest dates first. Order within a date is timed only when all rows are timed."""
    buckets = defaultdict(list)
    for row in data['rows']:
        if row['include']:
            buckets[canonical(row['component'])].append(row)
    result = {}
    for component, rows in buckets.items():
        days = defaultdict(list)
        for row in rows:
            days[date_parts(row['date'])[0].date()].append(row)
        ordered = []
        for day in sorted(days, reverse=True):
            same_day = days[day]
            if all(date_parts(row['date'])[1] for row in same_day):
                same_day = sorted(same_day, key=lambda r: date_parts(r['date'])[0], reverse=True)
            ordered.extend(same_day)
        result[component] = ordered
    return result


def result_cards(data: dict, include_id_panels: bool = True, blood_gas: dict | None = None, cbc: dict | None = None) -> list[dict]:
    """Structured lab cards shared by PDF, HTML and plain-text exports.

    Coagulation stays immediately below Hepatic in the laboratory area.
    Only inflammatory markers are routed to ID when include_id_panels is False.
    """
    from aed_levels import aed_component, LABELS as AED_LABELS
    from lysis_labs import lysis_component
    from lab_calculations import anion_gap, toxicology_component
    # Filter only these requested identities before ordering so an untimed
    # pending row cannot change the ordering of timed actual measurements.
    candidates = {'rows': [row for row in data['rows']
                            if canonical(row['component']) not in ENDOCRINE
                            or is_numeric_endocrine(row['value'])], 'notes': data['notes']}
    groups = ordered_components(candidates)
    from cbc import cbc_cards, cbc_component
    cards = cbc_cards(data, cbc)
    # A G-only RETICNUM result still belongs in the lower labs. Only Q
    # supplies the separate absolute reticulocyte trend in Hematology.
    has_q_retics = any(cbc_component(row['component']) == 'RETICNUM'
                       for row in (cbc or {}).get('rows', []))
    consumed = {key for key in groups if cbc_component(key)
                and (has_q_retics or cbc_component(key) != 'RETICNUM')}
    # Theophylline is displayed once in RESP, not again in the bottom lab area.
    consumed.add('THEOPH')
    consumed.add('VANCOTROUGH')
    consumed.update(MRSA_COMPONENTS)  # latest combined screen is in demographics
    consumed.update(key for key in groups if lysis_component(key))  # trends are in HEME
    # Normalize a display copy so historical source aliases remain one drug.
    aed_data = {'rows': [dict(row, component=aed_component(row['component']))
                         for row in data['rows'] if aed_component(row['component'])],
                'notes': []}
    aed_groups = ordered_components(aed_data)
    consumed.update(key for key in groups if aed_component(key))
    toxicology = data.get('_toxicology_card')
    if toxicology:
        consumed.update(key for key in groups if toxicology_component(key))
    for name, components, count, kind in (('BMP', BMP, 2, 'bmp'),):
        if not any(key in groups for key in components):
            continue
        for index in range(count):
            rows = {k: groups[k][index] for k in components if len(groups.get(k, [])) > index}
            if rows:
                cards.append({'title': name + (' | latest per component' if index == 0 else ' | preceding per component'),
                              'kind': kind, 'rows': rows,
                              'anion_gap': anion_gap(rows, data.get('_calculation_rows', data['rows']),
                                                     data.get('_calculations_allowed', True))})
        consumed.update(components)
    if toxicology:
        cards.append(toxicology)
    for name, components in PANELS.items():
        if name in ('CBC', 'BMP'):
            continue
        if name in ('Arterial gas', 'Venous gas', 'Capillary gas'):
            consumed.update(components)
            continue
        rows = {k: groups[k][0] for k in components if k in groups}
        if rows and (include_id_panels or name != 'Inflammatory'):
            cards.append({'title': name + ' | latest', 'kind': 'branch', 'rows': rows})
        consumed.update(components)
    from blood_gases import gas_card
    gas = gas_card(data, blood_gas)
    if gas:
        # After hepatic/coagulation, before any other ancillary results.
        insert_at = next((i for i, card in enumerate(cards) if card["title"].startswith("Inflammatory")), len(cards))
        cards.insert(insert_at, gas)
    aed_rows = {key: aed_groups[key][0] for key in AED_LABELS if key in aed_groups}
    if aed_rows:
        cards.append({'title': 'AED Drug Levels', 'kind': 'aed', 'rows': aed_rows})
    # Unknown analytes stay visible, without assigning guessed units or a panel.
    other = defaultdict(dict)
    for key, rows in groups.items():
        if key not in consumed and not is_lactate(key):
            # Reformat saved snapshots too, without changing their source panel.
            panel = 'Other labs' if key in ENDOCRINE else rows[0]['panel']
            other[panel][key] = rows[0]
    for name, rows in other.items():
        cards.append({'title': name + ' | latest', 'kind': 'branch', 'rows': rows})
    return cards


def is_numeric_lactate(value: str) -> bool:
    """Select measured results only, not specimen rejection or pending messages.

    Preserve the source value verbatim. Units are neither assumed nor converted.
    """
    return bool(re.fullmatch(
        r"[<>≤≥]?\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
        r"(?:\s*(?:mmol/L|mEq/L|mg/dL|mg/L|mmol/l|umol/L|µmol/L))?"
        r"(?:\s*(?:\*|\((?:H|L|HH|LL|A|C|CRIT|HIGH|LOW)\)))*",
        value.strip(), re.I))


def lactate_endpoints(data: dict) -> tuple[dict | None, dict | None, bool]:
    """Earliest/latest usable result ACROSS all documented lactate aliases.

    Dates are compared before source order. Within a day use times only when
    all candidate rows have them, otherwise retain Epic's newest-first order.
    No claim is made about the entire hospital course outside the pasted data.
    """
    candidates = [r for r in data['rows']
                  if r['include'] and is_lactate(r['component'])
                  and is_numeric_lactate(r['value'])]
    days = defaultdict(list)
    for row in candidates:
        days[date_parts(row['date'])[0].date()].append(row)
    ordered = []
    uncertain_days = set()
    for day in sorted(days, reverse=True):
        same_day = days[day]
        if all(date_parts(r['date'])[1] for r in same_day):
            same_day = sorted(same_day, key=lambda r: date_parts(r['date'])[0], reverse=True)
            # A tie can still contain different simultaneous specimen values.
            keys = [date_parts(r['date'])[0] for r in same_day]
            if len(keys) != len(set(keys)) and len({(r['component'], r['value']) for r in same_day}) > 1:
                uncertain_days.add(day)
        elif len(same_day) > 1:
            uncertain_days.add(day)
        ordered.extend(same_day)
    if not ordered:
        return None, None, False
    latest, earliest = ordered[0], ordered[-1]
    uncertain = any(date_parts(r['date'])[0].date() in uncertain_days for r in (earliest, latest))
    return earliest, latest, uncertain


def lactate_text(data: dict) -> str:
    earliest, latest, uncertain = lactate_endpoints(data)
    if latest is None:
        return ''
    def line(label: str, row: dict) -> str:
        # Source code is retained because different assays may use different units.
        return label + ': ' + row['value'] + ' [' + row['date'] + '; ' + row['component'] + ']'
    if earliest['id'] == latest['id']:
        return line('Lactate (only result)', latest)
    lines = [line('Lactate earliest', earliest), line('Lactate latest', latest)]
    if uncertain:
        lines.append('Same-date order follows source; timing unverified.')
    return '\n'.join(lines)


def theophylline_text(data: dict) -> str:
    """Latest included THEOPH result for RESP, without changing source records.

    Use the existing laboratory date/time and same-day ordering rules. Do not
    infer units, a therapeutic range, a missing result, or a medication dose.
    Original rows remain available for editing and exclusion in Labs / Vitals.
    """
    rows = ordered_components(data).get('THEOPH', [])
    if not rows:
        return ''
    row = rows[0]
    return 'Theophylline level: ' + row['value'] + ' [' + row['date'] + ']'


def display_component(component: str) -> str:
    """Use clear display labels without changing source codes or values."""
    from aed_levels import aed_component, LABELS as AED_LABELS
    aed = aed_component(component)
    if aed:
        return AED_LABELS[aed]
    key = canonical(component)
    if key == 'HUMMETARNA':
        return 'HMPV'
    if key in ENDOCRINE_LABELS:
        return ENDOCRINE_LABELS[key]
    return 'Anti-Xa (HEPLMW)' if key == 'HEPLMW' else component


def printable_source_notes(notes: list[str]) -> list[str]:
    return [text for text in notes if not re.match(
        r"^\s*(?:Source:\s*)?(?:No results? found|No lab exists|No data recorded)\b", text, re.I)]


def labs_text(data: dict, include_id_panels: bool = True, blood_gas: dict | None = None, cbc: dict | None = None) -> str:
    from lab_calculations import toxicology_date_text
    lines = []
    for card in result_cards(data, include_id_panels=include_id_panels, blood_gas=blood_gas, cbc=cbc):
        if card['kind'] == 'aed':
            values = []
            for row in card['rows'].values():
                values.append(display_component(row['component']) + ': ' + row['value']
                              + ' [Last checked: ' + row['date'] + ']')
            lines.append('AED Drug Levels: ' + ', '.join(values))
            continue
        if card['kind'] not in ('cbc', 'bmp'):
            lines.append(card['title'].split(' | ', 1)[0])
        for row in card['rows'].values():
            date = toxicology_date_text(row) if card['kind'] == 'toxicology' else row['date']
            lines.append(display_component(row['component']) + ': ' + row['value'] + (' [' + date + ']' if date else ''))
        if card['kind'] == 'bmp':
            gap = card['anion_gap']
            lines.append('Anion gap: ' + gap['value'])
        elif card['kind'] == 'toxicology' and card.get('note'):
            lines.append(card['note'])
    notes = printable_source_notes(data['notes'])
    if notes:
        lines.extend(['Source notes:'] + notes)
    return '\n'.join(lines)


def id_labs_text(data: dict) -> str:
    """Latest inflammatory results, including CRP and procalcitonin, for ID.

    Coagulation and anti-Xa stay in the bottom lab area below the hepatic panel.
    Matching dates can be shared in a group heading. Mixed dates stay attached
    to their own results. No units, ranges, or collection dates are inferred.
    """
    groups=ordered_components(data)
    lines=[]
    for title,components in (("Inflammatory markers", INFLAMMATORY),):
        rows=[groups[key][0] for key in components if key in groups]
        if not rows:
            continue
        dates={short_date(row["date"]) for row in rows}
        same=len(dates)==1
        heading=title+(" ["+next(iter(dates))+"]" if same else "")
        values=[]
        for row in rows:
            label=display_component(row["component"])
            text=label+": "+row["value"]
            if not same:
                text+=" ["+short_date(row["date"])+"]"
            values.append(text)
        lines.append(heading+": "+" | ".join(values))
    return "\n".join(lines)
