"""Run once in the existing app repository to update nutrition_display.py."""
from pathlib import Path

p = Path('nutrition_display.py')
s = p.read_text(encoding='utf-8')
anchor = '        parts.append(label("TPN (diet order):" if kind != "lipid" else "Lipids (diet order):") + " " + encode(text))'
addition = r'''
        if kind == "pn" and row.get("status", "active") == "active":
            from therapy_monitoring import monitoring_line
            trig = monitoring_line(sheet, "TRIG")
            if trig:
                parts[-1] += "\\n  " + encode(trig)'''
if addition in s:
    print('Diet-order monitoring already installed.')
elif s.count(anchor) != 1:
    raise SystemExit('Unexpected nutrition_display.py version; no changes made.')
else:
    updated = s.replace(anchor, anchor + addition)
    compile(updated, str(p), 'exec')
    p.write_text(updated, encoding='utf-8')
    print('Diet-order monitoring installed.')
