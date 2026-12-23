from datetime import datetime, timezone
from labs import parse_labs, canonical
from therapy_monitoring import monitoring_line

NOW = datetime(2026, 12, 22, 23, tzinfo=timezone.utc)

def test_monitoring():
    rows = [('TRIG','180 mg/dL','12/22/2026 0900'), ('trig','110 mg/dL','12/20/2026'), ('TRIG','135 mg/dL','12/21/2026'), ('CK','145','12/22/2026'), ('Lactate','1.2','12/22/2026'), ('TRIG','999','12/23/2026')]
    sheet = {'labs': {'rows': [dict(id=str(i), component=c, value=v, date=d, include=True) for i,(c,v,d) in enumerate(rows)]}}
    assert monitoring_line(sheet, 'TRIG', True, NOW) == 'TRIG: 110 mg/dL -> 135 mg/dL -> 180 mg/dL [12/22/2026]'
    assert monitoring_line(sheet, 'TRIG', False, NOW) == 'TRIG: 180 mg/dL [12/22/2026]'
    assert monitoring_line(sheet, 'CK', True, NOW) == 'CK: 145 [12/22/2026]'
    assert monitoring_line(sheet, 'LACTATE', True, NOW) == 'Lactate: 1.2 [12/22/2026]'
    assert canonical('digoxin') == 'DIGOXIN'
    assert monitoring_line(dict(sheet, import_warnings={'g': []}), 'TRIG', True, NOW) == ''
