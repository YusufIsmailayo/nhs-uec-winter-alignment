"""Compare the flu sheet in NHS England's 17 and 24 December 2026 UEC sitrep files, trust by trust.

Run from the repository root: python src/compare_flu_revision.py
Flu patients = general and acute (G&A) plus critical care flu beds, all acute trusts, daily average for the week.
"""
from pathlib import Path
import hashlib

import openpyxl

FOLDER = Path(__file__).resolve().parents[1] / "data" / "revisions"
FILES = {
    "17 December": ("uec_sitrep_2026-27_published_2026-12-17.xlsx", "aff4518fedde2d2952586d7d6e594e74e89365db30c2f45a9491e9b648047fb3"),
    "24 December": ("uec_sitrep_2026-27_published_2026-12-24.xlsx", "86dab5b488e29189b7eb92ea2ec46dd402b19120b91633b56afd08258110b9a2"),
}
ENGLAND = "ENGLAND (All Acute Trusts)"
BEFORE, REVISED = "2026-11-30", "2026-12-07"      # Mondays: week to 6 December, week to 13 December


def load(name, expected):
    """Return {trust code: name}, {trust code: {date: flu patients}} and the trust-days marked as missing."""
    path = FOLDER / name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, f"{name} is not the file described in the README"
    rows = list(openpyxl.load_workbook(path, read_only=True, data_only=True)["Flu"].iter_rows(values_only=True))
    h = next(i for i, r in enumerate(rows) if "Code" in r)
    code, first = rows[h].index("Code"), rows[h].index("G&A flu beds")
    dates = [(c, str(d)[:10]) for c, d in enumerate(rows[h - 1]) if c >= first and d is not None]
    names, flu, marked = {}, {}, []
    for r in rows[h + 1:]:
        if not r[code] or not r[code + 1]:
            continue
        key = r[code] if r[code] != "-" else r[code + 1]
        names[key] = r[code + 1]
        cells = {d: r[c:c + 2] for c, d in dates}
        for d, pair in cells.items():
            if not all(isinstance(v, (int, float)) for v in pair):
                marked.append((r[code + 1], d))
        flu[key] = {d: sum(v for v in pair if isinstance(v, (int, float))) for d, pair in cells.items()}
    return names, flu, marked


names, old, old_marked = load(*FILES["17 December"])
_, new, new_marked = load(*FILES["24 December"])
trusts = [k for k in new if not k.startswith("ENGLAND")]
assert set(old) == set(new)
days = sorted(old[ENGLAND])
week = lambda start: days[days.index(start):days.index(start) + 7]
average = lambda data, keys, start: sum(data[k][d] for k in keys for d in week(start)) / 7

print("Trust-days left blank or marked as missing in the flu sheet:")
print("   17 December file:", old_marked or "none")
print("   24 December file:", new_marked or "none")
assert not any(d in week(BEFORE) + week(REVISED) for _, d in old_marked + new_marked)
print("\n1. England, average flu patients a day")
for label, start in (("week to 6 December", BEFORE), ("week to 13 December", REVISED)):
    print(f"   {label}: 17 December file {average(old, [ENGLAND], start):,.0f}, 24 December file {average(new, [ENGLAND], start):,.0f}")

changed = [(k, d) for k in trusts for d in days if old[k][d] != new[k][d]]
print("\n2. What changed: trust-days whose total moved, by week starting")
for s in days[::7]:
    print(f"   {s}: {sum(d in week(s) for _, d in changed)}")

filled = {}
for k, d in changed:
    if old[k][d] == 0:
        filled.setdefault(k, []).append(d)
gain, total = sum(new[k][d] for k in filled for d in filled[k]), sum(new[k][d] - old[k][d] for k, d in changed)
print(f"\n3. Zeros that became patients: {len(filled)} trusts, {sum(map(len, filled.values()))} trust-days, {gain} of the net {total} patient-days added ({gain / total:.0%})")
for k, ds in filled.items():
    print(f"   {names[k]}: {', '.join(f'{d[5:]}: 0 to {new[k][d]}' for d in ds)}")

print("\n4. The same trusts in the week to 6 December, 24 December file (not revised)")
for k in filled:
    values = [new[k][d] for d in week(BEFORE)]
    if 0 in values:
        print(f"   {names[k]}: {values}")

steady = [k for k in trusts if all(new[k][d] > 0 for s in (BEFORE, REVISED) for d in week(s))]
a, b = average(new, steady, BEFORE), average(new, steady, REVISED)
print(f"\n5. Trusts with flu patients on every day of both weeks: {len(steady)} of {len(trusts)}")
print(f"   week to 6 December {a:,.0f}, week to 13 December {b:,.0f}, change {b - a:+.0f} ({b / a - 1:+.1%})")
print("\nLimit: a zero can be real, mostly at small specialist trusts. The files do not say which zeros are missing returns.")
