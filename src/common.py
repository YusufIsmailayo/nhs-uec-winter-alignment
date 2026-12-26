"""Shared paths and parsers for the winter-alignment pipeline.

Every UEC sitrep and ambulance time-series workbook is a wide sheet: one row per
trust, one block of columns per day. The layouts change from winter to winter
(sheet names, column labels, where the date row sits), so I parse every sheet
into one long table first and only then map labels to measures. The mapping is
explicit and saved, so anyone can see which column fed which number.
"""
from pathlib import Path
import datetime as dt
import hashlib
import re

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BRONZE = ROOT / "data" / "bronze"
SILVER = ROOT / "data" / "silver"
GOLD = ROOT / "data" / "gold"
for _p in (SILVER, GOLD, GOLD / "charts"):
    _p.mkdir(parents=True, exist_ok=True)

WINTERS = ["2020-21", "2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27"]
SATH = "RXW"  # The Shrewsbury and Telford Hospital NHS Trust
ENG_ALL, ENG_T1 = "ENG_ALL", "ENG_T1"

_CODE_RE = re.compile(r"^[A-Z0-9]{3,5}$")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(s) -> str:
    """Lower-case, collapse spaces, drop trailing footnote digits ('Over 30 minutes1')."""
    s = re.sub(r"\s+", " ", str(s)).strip()
    s = re.sub(r"(?<=[a-z)])\d$", "", s)
    return s.lower()


def _is_date(v) -> bool:
    return isinstance(v, (dt.datetime, pd.Timestamp)) and not pd.isna(v)


def parse_sheet(raw: pd.DataFrame, winter: str, source: str, sheet: str) -> pd.DataFrame:
    """Turn one wide sheet into long rows: winter, source, sheet, date, org_code, org_name, region, metric, value.

    Rules, checked against every sheet of every winter in notebook 02:
    - The header row is the first row with a 'Code' or 'NHS Trust code' cell.
    - If the header row itself holds dates, the sheet has one measure per day and the measure is the sheet name.
    - Otherwise the date sits in the nearest row above the header that has dates, once per day block,
      and is carried right across the block. In the newer ambulance files the row directly above the
      header holds a group label ('Count of all handovers', 'Proportion of handovers'), also carried right
      within the day block, and prefixed to the metric.
    """
    vals = raw.values
    hi = next(i for i in range(min(30, len(vals)))
              if any(isinstance(c, str) and c.strip() in ("Code", "NHS Trust code") for c in vals[i]))
    hdr = vals[hi]
    col_of = {str(c).strip(): j for j, c in enumerate(hdr) if isinstance(c, str)}
    code_col = col_of.get("Code", col_of.get("NHS Trust code"))
    name_col = col_of.get("Name", col_of.get("NHS Trust Name"))
    region_col = col_of.get("NHS England Region", col_of.get("Region"))

    ncol = vals.shape[1]
    date_of, metric_of = {}, {}
    if sum(_is_date(c) for c in hdr) > 1:
        for j in range(name_col + 1, ncol):
            if _is_date(hdr[j]):
                date_of[j], metric_of[j] = pd.Timestamp(hdr[j]).normalize(), sheet.strip()
    else:
        di = next(i for i in range(hi - 1, max(hi - 4, -1), -1)
                  if any(_is_date(c) for c in vals[i][name_col + 1:]))
        group_row = vals[hi - 1] if di < hi - 1 else None
        cur_date, cur_group = None, ""
        for j in range(name_col + 1, ncol):
            if _is_date(vals[di][j]):
                cur_date, cur_group = pd.Timestamp(vals[di][j]).normalize(), ""
            if group_row is not None and isinstance(group_row[j], str) and group_row[j].strip():
                cur_group = _norm(group_row[j])
            lab = hdr[j]
            if cur_date is None or lab is None or (isinstance(lab, float) and np.isnan(lab)):
                continue
            date_of[j] = cur_date
            metric_of[j] = f"{cur_group}: {_norm(lab)}" if cur_group else _norm(lab)

    rows = []
    for i in range(hi + 1, len(vals)):
        code, name = vals[i][code_col], vals[i][name_col]
        name_s = str(name).strip() if isinstance(name, str) else ""
        if name_s.upper().startswith("ENGLAND"):
            code_s = ENG_T1 if "TYPE 1" in name_s.upper() else ENG_ALL
        elif isinstance(code, str) and _CODE_RE.match(code.strip().rstrip("*")):
            # A trailing '*' marks a footnote (2022-23: 'RA4*', Yeovil, merged into Somerset in April 2023).
            code_s = code.strip().rstrip("*")
        else:
            continue  # blank spacer rows, indicator rows, footnotes
        region = vals[i][region_col] if region_col is not None else None
        for j, d in date_of.items():
            rows.append((code_s, name_s, region, d, metric_of[j], vals[i][j]))
    out = pd.DataFrame(rows, columns=["org_code", "org_name", "region", "date", "metric", "raw_value"])
    out["value"] = pd.to_numeric(out["raw_value"].where(out["raw_value"].map(lambda v: isinstance(v, (int, float, np.number)))),
                                 errors="coerce")
    out.insert(0, "sheet", sheet.strip())
    out.insert(0, "source", source)
    out.insert(0, "winter", winter)
    return out.drop(columns="raw_value")


def read_all_long() -> pd.DataFrame:
    """Every sheet of every Bronze workbook as one long table."""
    frames = []
    for source in ("uec_sitrep", "ambulance"):
        for f in sorted((BRONZE / source).glob("*.xlsx")):
            winter = f.stem.split("_")[-1]
            for sheet, raw in pd.read_excel(f, sheet_name=None, header=None).items():
                frames.append(parse_sheet(raw, winter, source, sheet))
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------- measure map
# Each measure is the sum of one or more (sheet, metric) columns. Where a winter has a total sheet I use it;
# 2021-22 has only adult and paediatric G&A sheets, so I add them. Labels are normalised by _norm().
def _total_or_split(total_sheets, total_metric, adult, paeds):
    return [("total", [("|".join(total_sheets), total_metric)]), ("split", [adult, paeds])]


MEASURE_RULES = {
    "ga_open": _total_or_split(["G&A beds", "Total G&A beds"], "total beds open|total g&a beds open",
                               ("Adult G&A beds", "adult g&a beds open"), ("Paediatric G&A beds", "paeds g&a beds open")),
    "ga_occ": _total_or_split(["G&A beds", "Total G&A beds"], "total beds occ'd|total g&a beds occ'd",
                              ("Adult G&A beds", "adult g&a beds occ'd"), ("Paediatric G&A beds", "paeds g&a beds occ'd")),
    "ga_core_open": [("total", [("Total G&A Core Esc beds", "total core beds open")])],
    "ga_escalation_open": [("total", [("Total G&A Core Esc beds", "total escalation beds open")])],
    "cc_adult_open": [("total", [("Adult critical care", "cc adult open")])],
    "cc_adult_occ": [("total", [("Adult critical care", "cc adult occ")])],
    "flu_ga": [("total", [("Flu", "g&a flu beds")])],
    "flu_cc": [("total", [("Flu", "cc flu beds")])],
    "dv_closed": [("total", [("D&V, Norovirus", "beds closed")]),
                  ("split", [("Adult D&V, Norovirus", "adult d&v beds closed"), ("Paediatric D&V, Norovirus", "paeds d&v beds closed")])],
    "los_7plus": [("total", [("Beds Occ by long stay patients", "> 7 days")])],
    "los_14plus": [("total", [("Beds Occ by long stay patients", "> 14 days")])],
    "los_21plus": [("total", [("Beds Occ by long stay patients", "> 21 days")])],
    "diverts": [("total", [("A&E Diverts", "A&E Diverts")])],
    "closures": [("total", [("A&E Closures", "A&E Closures")])],
    # Ambulance handovers: two definitions. v1 (to 2022-23) counts arrivals by ambulance and delays from them.
    # v2 (2023-24 on) counts all handovers, ED and non-ED, and gives the share over 60 minutes of those with a known time.
    "amb_v1_arrivals": [("total", [("Ambulance Arrivals and Delays", "arriving by ambulance")])],
    "amb_v1_over60": [("total", [("Ambulance Arrivals and Delays", "delay >60 mins")])],
    "amb_v2_known": [("total", [("All handovers|Handovers", "count of all handovers (ed and non-ed inclusive): handover time known")])],
    "amb_v2_over60": [("total", [("All handovers|Handovers", "count of all handovers (ed and non-ed inclusive): over 60 minutes")])],
}


def build_measure_map(long: pd.DataFrame) -> pd.DataFrame:
    """For each winter and measure, the (source, sheet, metric) columns that feed it. First matching rule wins."""
    cols = long[["winter", "source", "sheet", "metric"]].drop_duplicates()
    out = []
    for winter in WINTERS:
        w = cols[cols.winter == winter]
        for measure, rules in MEASURE_RULES.items():
            for rule_name, parts in rules:
                hits = []
                for sheet_pat, metric_pat in parts:
                    sheets = sheet_pat.split("|")
                    metrics = [_norm(m) for m in metric_pat.split("|")]
                    m = w[w.sheet.isin(sheets) & w.metric.map(_norm).isin(metrics)]
                    hits.append(m)
                if all(len(h) == 1 for h in hits):
                    for h in hits:
                        out.append({"winter": winter, "measure": measure, "rule": rule_name, **h.iloc[0][["source", "sheet", "metric"]].to_dict()})
                    break
    return pd.DataFrame(out)


def trust_day(long: pd.DataFrame, mmap: pd.DataFrame) -> pd.DataFrame:
    """One row per winter, org and date, one column per measure. A measure built from two columns is
    missing if either column is missing, rather than silently half-counted."""
    key, col = ["winter", "org_code", "date", "measure"], ["source", "sheet", "metric"]
    # Each column in the files must feed one measure at most. If the map repeats one, I stop here.
    m = long.merge(mmap, on=["winter"] + col, validate="many_to_one")
    # First I collapse repeated rows for the same trust, day and column. In 2020-21 two rows share the code RYR
    # and take turns: one is blank whenever the other is filled in. min_count=1 keeps a blank only if both are.
    cells = m.groupby(key + col)["value"].sum(min_count=1)
    # Then I add up the columns, and keep the total only if I have as many as the measure map says I need.
    got = cells.groupby(level=key).agg(["sum", "count"])
    need = mmap.groupby(["winter", "measure"]).size().rename("need")
    got = got.join(need, on=["winter", "measure"])
    wide = got["sum"].where(got["count"] == got["need"]).unstack("measure").reset_index()
    names = (long[~long.org_code.isin([ENG_ALL, ENG_T1])]
             .sort_values("date").groupby("org_code")[["org_name", "region"]].last())
    wide = wide.merge(names, left_on="org_code", right_index=True, how="left")
    wide["week"] = week_from_w0(wide["winter"], wide["date"])
    lead = ["winter", "org_code", "org_name", "region", "date", "week"]
    return wide[lead + [c for c in MEASURE_RULES if c in wide.columns]].sort_values(lead[:1] + ["org_code", "date"]).reset_index(drop=True)


# ---------------------------------------------------------------- week alignment
def w0_monday(winter: str) -> pd.Timestamp:
    """W0 is the Monday-to-Sunday week that contains 1 December of the winter's first year."""
    d = pd.Timestamp(f"{winter[:4]}-12-01")
    return d - pd.Timedelta(days=d.weekday())


def week_from_w0(winter: pd.Series, date: pd.Series) -> pd.Series:
    anchor = winter.map(w0_monday)
    return ((pd.to_datetime(date) - anchor).dt.days // 7).astype(int)


# ---------------------------------------------------------------- trust-week rates
MIN_GA_BEDS = 100      # a trust-week counts as acute if it averages at least this many G&A beds open
MIN_HANDOVERS = 50     # a handover rate needs at least this many handovers (or arrivals) in the week

# Rates where a higher value means more pressure. Each is a ratio of weekly sums, so busy days weigh more.
RATES = {
    "occupancy": ("G&A bed occupancy", "share of open G&A beds occupied"),
    "flu_per_100_beds": ("Flu patients per 100 G&A beds", "G&A plus critical care flu beds, per 100 G&A beds open"),
    "handover_60_v2": ("Handovers over 60 minutes", "share of handovers with a known time that took over 60 minutes (2023-24 on)"),
    "handover_60_v1": ("Arrivals delayed over 60 minutes", "share of ambulance arrivals delayed over 60 minutes (to 2022-23)"),
    "long_stay_21_per_100": ("Patients in hospital 21+ days", "beds occupied by patients staying 21+ days, per 100 occupied G&A beds"),
    "escalation_share": ("Escalation beds", "escalation beds as a share of G&A beds open (2023-24 on)"),
    "cc_occupancy": ("Adult critical care occupancy", "share of open adult critical care beds occupied"),
}


def apply_rules(wk: pd.DataFrame, min_beds: float = None, min_handovers: float = None) -> pd.DataFrame:
    """The three columns that depend on my thresholds. trust_week() calls this with the defaults;
    notebook 06 calls it with alternatives on the same weekly sums, so the rules live in one place."""
    min_beds = MIN_GA_BEDS if min_beds is None else min_beds
    min_handovers = MIN_HANDOVERS if min_handovers is None else min_handovers
    wk = wk.copy()
    wk["acute"] = wk.ga_beds >= min_beds
    wk["handover_60_v2"] = (wk.amb_v2_over60 / wk.amb_v2_known).where(wk.amb_v2_known >= min_handovers)
    wk["handover_60_v1"] = (wk.amb_v1_over60 / wk.amb_v1_arrivals).where(wk.amb_v1_arrivals >= min_handovers)
    return wk


def trust_week(td: pd.DataFrame) -> pd.DataFrame:
    """Weekly sums per trust over full weeks only (all seven days present for that measure), then the rates."""
    sums = td.groupby(["winter", "org_code", "week"])[list(MEASURE_RULES)].agg(lambda s: s.sum() if s.notna().sum() == 7 else np.nan)
    wk = sums.reset_index()
    names = td.sort_values("date").groupby("org_code")[["org_name", "region"]].last()
    wk = wk.merge(names, left_on="org_code", right_index=True, how="left")
    wk["ga_beds"] = wk.ga_open / 7
    wk = apply_rules(wk)
    wk["occupancy"] = wk.ga_occ / wk.ga_open
    wk["flu_per_100_beds"] = (wk.flu_ga + wk.flu_cc) / wk.ga_open * 100
    wk["long_stay_21_per_100"] = wk.los_21plus / wk.ga_occ * 100
    wk["escalation_share"] = wk.ga_escalation_open / wk.ga_open
    wk["cc_occupancy"] = (wk.cc_adult_occ / wk.cc_adult_open).where(wk.cc_adult_open > 0)
    return wk


def share_worse_than(values: pd.Series, x: float) -> float:
    """Share of the comparison values that x exceeds, counting ties as half. 0.9 = more pressure than 90% of them."""
    v = values.dropna()
    return ((v < x).sum() + 0.5 * (v == x).sum()) / len(v) if len(v) else np.nan


def rank_worst_first(values: pd.Series, x: float) -> int:
    """1 = the highest value in the comparison set. Ties share the best (lowest) rank."""
    return int((values.dropna() > x).sum() + 1)
