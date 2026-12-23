"""Dated monitoring results from included, measured section-G labs."""
from labs import date_parts, is_numeric_level
from lab_windows import analyte, clock, eligible_time, ordered
import re


def monitoring_rows(sheet, component, as_of=None):
    if not sheet or 'g' in sheet.get('import_warnings', {}):
        return []
    now = clock(as_of)
    return ordered([r for r in sheet.get('labs', {}).get('rows', [])
                    if r.get('include') and analyte(r.get('component', '')) == component
                    and is_numeric_level(r.get('value', ''))
                    and not re.match(r'^[<>≤≥]?\s*-', r['value'].strip())
                    and eligible_time(r, now)])


def monitoring_line(sheet, component, trend=False, as_of=None):
    rows = monitoring_rows(sheet, component, as_of)
    if not rows:
        return ''
    day, _ = date_parts(rows[0]['date'])
    values = list(reversed(rows)) if trend else rows[:1]
    label = 'Lactate' if component == 'LACTATE' else component
    return label + ': ' + ' -> '.join(r['value'] for r in values) + f' [{day.month}/{day.day}/{day.year}]'


def active_order(row, sheet):
    from problem_review import _medication_active
    return bool(sheet and 'b' not in sheet.get('import_warnings', {}) and _medication_active(row, clock()))


def medication_monitoring(row, sheet):
    from medications import match_name
    from pn_orders import parenteral_kind
    if not active_order(row, sheet):
        return []
    name = match_name(row.get('name', ''))
    if re.match(r'^(?:propofol|diprivan)(?=$|[\s(,])', name, re.I):
        return [line for key in ('CK', 'TRIG', 'LACTATE') if (line := monitoring_line(sheet, key, True))]
    if parenteral_kind(name) == 'pn':
        line = monitoring_line(sheet, 'TRIG')
        return [line] if line else []
    return []
