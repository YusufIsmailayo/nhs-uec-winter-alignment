"""How much do suspect zeros in the flu sheet change the article's flu figures?

Run notebook 02 first (it builds data/silver), then from the repository root: python src/check_flu_zeros.py

A zero is "suspect" when the trust's typical flu count within 14 days either side, ignoring zeros, is 10 or more.
That is my rule, not NHS England's: the files do not say which zeros are missing returns. So each result is shown
under several treatments, including one that fills nothing.
"""
import pandas as pd

import common as c

SUSPECT_AT = 10
NOW, XMAS = ("2026-27", 0), ("2022-23", 4)     # week from 30 November 2026; week from 26 December 2022
LATER_FILE = c.ROOT / "data" / "revisions" / "uec_sitrep_2026-27_published_2026-12-24.xlsx"

# Flu patients per trust per day: every winter as built by notebook 02, then 7 to 20 December 2026 from the later file
td = pd.read_parquet(c.SILVER / "trust_day.parquet")
base = td[td.flu_ga.notna()].assign(flu=lambda x: x.flu_ga + x.flu_cc.fillna(0))[["winter", "org_code", "org_name", "date", "flu", "ga_open"]]
raw = pd.read_excel(LATER_FILE, sheet_name="Flu", header=None)
later = c.parse_sheet(raw, "2026-27", "uec_sitrep", "Flu")
later = later[~later.org_code.isin([c.ENG_ALL, c.ENG_T1])]
later = later.groupby(["winter", "org_code", "org_name", "date"]).value.sum(min_count=2).rename("flu").dropna().reset_index()
last = base[base.winter == "2026-27"].date.max()
check = base[base.winter == "2026-27"].merge(later, on=["org_code", "date"])
assert (check.flu_x == check.flu_y).all(), "the later file changed a day the article uses"
f = pd.concat([base, later[later.date > last]], ignore_index=True).sort_values(["winter", "org_code", "date"]).reset_index(drop=True)
f["week"] = c.week_from_w0(f.winter, f.date)

g = f.assign(nz=f.flu.where(f.flu > 0), day=f.date.where(f.flu > 0)).groupby(["winter", "org_code"])
typical = g.nz.transform(lambda s: s.rolling(29, center=True, min_periods=1).median())
before, after = g.nz.ffill(), g.nz.bfill()
gap = pd.concat([(f.date - g.day.ffill()).dt.days, (g.day.bfill() - f.date).dt.days], axis=1).min(axis=1)
suspect = (f.flu == 0) & (typical >= SUSPECT_AT)
sides = pd.concat([before, after], axis=1)
f["mid"] = f.flu.where(~suspect, sides.mean(axis=1))                       # average of the nearest counts either side
f["low"] = f.flu.where(~suspect, sides.min(axis=1))                        # the lower of the two
f["near"] = f.flu.where(~(suspect & (gap <= 7)), sides.min(axis=1))        # the lower, and only within 7 days of a real count

wk = pd.read_parquet(c.GOLD / "trust_week.parquet")
acute = set(wk[(wk.winter == NOW[0]) & (wk.week == NOW[1]) & wk.acute].org_code)
w0 = f[(f.winter == NOW[0]) & (f.week == NOW[1]) & f.org_code.isin(acute)]
sus0 = suspect.loc[w0.index]


def place(x, col):
    r = x.groupby("org_code")[[col, "ga_open"]].sum()
    r = 100 * r[col] / r.ga_open
    return f"SaTH {r[c.SATH]:.1f}, median {r.median():.1f}, rank {c.rank_worst_first(r, r[c.SATH])} of {len(r)}"


print("1. SaTH's flu per 100 G&A beds, week from 30 November 2026")
print("   as in the article:                   ", place(w0, "flu"))
print(f"   suspect zeros: {sus0.sum()} trust-days at {w0[sus0].org_code.nunique()} of {len(acute)} acute trusts")
for name, n in w0[sus0].groupby("org_name").size().items():
    print(f"      {name}: {n}")
print("   suspect days dropped:                ", place(w0[~sus0], "flu"))
print("   filled, average of either side:      ", place(w0, "mid"))
print("   filled, lower of either side:        ", place(w0, "low"))
print("   every trust with any zero dropped:   ", place(w0[~w0.org_code.isin(w0[w0.flu == 0].org_code)], "flu"))
own = wk[(wk.org_code == c.SATH) & wk.flu_per_100_beds.notna()]
this = own[(own.winter == NOW[0]) & (own.week == NOW[1])].flu_per_100_beds.iloc[0]
print(f"   SaTH's own weeks that were higher: {(own.flu_per_100_beds > this).sum()} of {len(own)}; its own suspect zeros in any winter: {(suspect & (f.org_code == c.SATH)).sum()}")

print("\n2. Is 5,793 the highest week since flu beds were first counted? Average patients a day, England")
full = f.groupby(["winter", "week"]).date.nunique() == 7
e = (f.groupby(["winter", "week"])[["flu", "mid", "low", "near"]].sum() / 7)[full]
e.insert(0, "from", f.groupby(["winter", "week"]).date.min().dt.strftime("%d %b %Y"))
e["suspect"] = suspect.groupby([f.winter, f.week]).sum()
e.columns = ["week from", "as filed", "filled, average", "filled, lower", "filled, lower, 7 days", "suspect trust-days"]
print(e.sort_values("filled, average", ascending=False).head(6).round(0).to_string(index=False, float_format="{:,.0f}".format))

a = f[(f.winter == XMAS[0]) & (f.week == XMAS[1])].groupby("org_code").flu
b = f[(f.winter == NOW[0]) & (f.week == NOW[1])].groupby("org_code").flu
same = sorted(set(a.min()[a.min() > 0].index) & set(b.min()[b.min() > 0].index))
print(f"\n3. Nothing filled: the {len(same)} trusts with flu patients on every day of both weeks")
print(f"   week from 26 December 2022: {a.sum()[same].sum() / 7:,.0f}; week from 30 November 2026: {b.sum()[same].sum() / 7:,.0f}")

x = f[(f.winter == XMAS[0]) & (f.week == XMAS[1]) & suspect]
add = ((x.mid - x.flu).groupby(x.org_name).sum() / 7).sort_values(ascending=False)
print(f"\n4. Christmas week 2022: {len(x)} suspect trust-days at {x.org_code.nunique()} trusts. The three that add most:")
for name in add.index[:3]:
    t = f[(f.org_name == name) & (f.winter == XMAS[0])].set_index("date").flu
    first = t[t > 0].loc["2022-12-26":].index[0]
    prev = t[:first][t[:first] > 0].index[:-1]
    start = prev[-1] + pd.Timedelta(days=1) if len(prev) else t.index[0]
    print(f"   {name}: zero from {start:%d %b %Y} to {first - pd.Timedelta(days=1):%d %b %Y}, then {t[first]:.0f} on {first:%d %b}")
