"""Generates the notebooks. Run once; the notebooks themselves are the deliverable."""
import sys
import nbformat as nbf
from pathlib import Path

ONLY = sys.argv[1:]   # e.g. "03" rebuilds only notebook 03; no argument rebuilds all

NB = Path(__file__).resolve().parents[1] / "notebooks"
NB.mkdir(exist_ok=True)
HEAD = ("import sys\nsys.path.insert(0, '../src')\nimport pandas as pd\nimport numpy as np\nimport common as c\n"
        "pd.options.display.float_format = '{:,.2f}'.format\npd.options.display.width = 200\npd.options.display.max_rows = 120\n")


def build(name, cells):
    if ONLY and name[:2] not in ONLY:
        return
    nb = nbf.v4.new_notebook()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nb.cells = [nbf.v4.new_markdown_cell(t) if k == "md" else nbf.v4.new_code_cell(t) for k, t in cells]
    nbf.write(nb, NB / name)


# ---------------------------------------------------------------- 01
build("01_bronze_manifest.ipynb", [
    ("md", "# 01 Bronze manifest\n"
           "I keep every downloaded file untouched. When I downloaded them I wrote a SHA-256 and source URL for each into "
           "`data/bronze/manifest.tsv`. Here I recompute the hashes and stop if any file has changed since."),
    ("code", HEAD),
    ("code", """manifest = pd.read_csv(c.BRONZE / 'manifest.tsv', sep='\\t')
manifest['sha256_now'] = [c.sha256(c.BRONZE / f) for f in manifest.file]
manifest['unchanged'] = manifest.sha256 == manifest.sha256_now
print((c.BRONZE / 'downloaded_at_utc.txt').read_text().strip(), '- download time (UTC)')
manifest[['file', 'bytes', 'unchanged', 'source_url']]"""),
    ("code", """assert manifest.unchanged.all(), 'a Bronze file no longer matches the hash recorded at download'
on_disk = {str(p.relative_to(c.BRONZE)) for p in c.BRONZE.rglob('*') if p.suffix in {'.xlsx', '.pdf'}}
assert on_disk == set(manifest.file), f'files on disk without a manifest row: {on_disk - set(manifest.file)}'
manifest.drop(columns='sha256_now').to_parquet(c.BRONZE / 'manifest.parquet', index=False)
print(len(manifest), 'files, all unchanged since download')"""),
])

# ---------------------------------------------------------------- 02
build("02_silver_tables.ipynb", [
    ("md", "# 02 Silver tables\n"
           "Seven UEC sitrep workbooks (2020-21 to 2026-27) and five ambulance handover workbooks (2022-23 to 2026-27). "
           "The layouts change from winter to winter, so I parse every sheet into one long table "
           "(`c.parse_sheet`), check it against itself, and only then map column labels to measures."),
    ("code", HEAD),
    ("code", """long = c.read_all_long()
print(f'{len(long):,} cells from', long.groupby(['winter', 'source', 'sheet']).ngroups, 'sheets')
inv = (long.groupby(['winter', 'source', 'sheet'])
       .agg(first=('date', 'min'), last=('date', 'max'), days=('date', 'nunique'), orgs=('org_code', 'nunique'),
            metrics=('metric', 'nunique'), sath=('org_code', lambda s: c.SATH in set(s))))
inv"""),
    ("md", "## Check 1: one value per trust, day and column\n"
           "I expect one exception. In 2020-21 two rows carry the code RYR, Western Sussex and University Hospitals "
           "Sussex, because the merger took effect in April 2021 and the file already uses the new code for both. "
           "The rows take turns: Western Sussex is filled in to 28 March 2021 and University Hospitals Sussex from "
           "29 March. `c.trust_day` uses whichever row is filled in."),
    ("code", """prov = long[~long.org_code.isin([c.ENG_ALL, c.ENG_T1])]
k = ['winter', 'source', 'sheet', 'metric', 'org_code', 'date']
dups = prov[prov.duplicated(k, keep=False)]
print(dups.groupby(['winter', 'org_code']).org_name.unique())
assert set(map(tuple, dups[['winter', 'org_code']].drop_duplicates().values)) == {('2020-21', 'RYR')}"""),
    ("md", "## Check 2: trust rows add up to each file's ENGLAND row\n"
           "Proportions and mean times are not additive, so I leave them out. Before I handled the footnote marker "
           "on Yeovil's code ('RA4*', 2022-23) this check was ~375 beds short on 139 of 140 days, which is how I found it."),
    ("code", """additive = ~long.metric.str.startswith(('proportion of handovers', 'handover time: mean'))
s = prov[additive.loc[prov.index]].groupby(['winter', 'source', 'sheet', 'metric', 'date']).value.sum(min_count=1)
e = long[additive & (long.org_code == c.ENG_ALL)].set_index(['winter', 'source', 'sheet', 'metric', 'date']).value
diff = (s - e).dropna()
by_sheet = diff.groupby(level=['winter', 'source', 'sheet']).agg(cells='size', exact_share=lambda x: (x.abs() < 1e-6).mean(),
                                                               max_abs_diff=lambda x: x.abs().max())
print(f'{(diff.abs() < 1e-6).mean():.2%} of {len(diff):,} sheet-column-days add up exactly')
by_sheet[by_sheet.exact_share < 1]"""),
    ("code", """# Every sitrep sheet now adds up exactly. The residual gaps are all in the ambulance handover files: at most
# 4 handovers or 1.5 hours on about 1 day in 20. They look like late or revised returns that reached the ENGLAND
# row but not the trust row. None can move a weekly average noticeably, but I hold myself to a bound.
worst = diff.abs().groupby(level=['winter', 'source', 'sheet', 'metric']).max()
print(worst.sort_values(ascending=False).head(8))
assert worst.max() <= 10, 'a trust-sum gap larger than 10 means a parsing problem, not a late return'"""),
    ("md", "## Measure map\n"
           "Each measure is one column, or the sum of two (2021-22 has adult and paediatric G&A sheets but no total). "
           "Ambulance handovers change definition between 2022-23 and 2023-24, so they are two measures, not one: "
           "`amb_v1_*` counts arrivals by ambulance and delays over 60 minutes; `amb_v2_*` counts all handovers "
           "(ED and non-ED) with a known handover time and those over 60 minutes."),
    ("code", """mmap = c.build_measure_map(long)
grid = (mmap.pivot_table(index='measure', columns='winter', values='rule', aggfunc=lambda s: '+'.join(s))
        .reindex(list(c.MEASURE_RULES)).fillna('·'))
grid"""),
    ("code", """# The measures I expect in each winter. If a label changes in a future file this fails rather than leaving a hole.
expect = {m: c.WINTERS for m in ['ga_open', 'ga_occ', 'cc_adult_open', 'cc_adult_occ', 'dv_closed', 'los_7plus',
                                 'los_14plus', 'los_21plus', 'diverts', 'closures']}
expect.update({m: c.WINTERS[1:] for m in ['flu_ga', 'flu_cc']})
expect.update({m: c.WINTERS[3:] for m in ['ga_core_open', 'ga_escalation_open', 'amb_v2_known', 'amb_v2_over60']})
expect.update({m: c.WINTERS[:3] for m in ['amb_v1_arrivals', 'amb_v1_over60']})
missing = [(m, w) for m, ws in expect.items() for w in ws if grid.loc[m, w] == '·']
assert not missing, missing
mmap"""),
    ("md", "## Trust-day table and week alignment\n"
           "W0 is the Monday-to-Sunday week containing 1 December. Week numbers count from there, so the same "
           "week number means the same point in every winter, whatever date the collection started."),
    ("code", """td = c.trust_day(long, mmap)
england = td[td.org_code.isin([c.ENG_ALL, c.ENG_T1])].reset_index(drop=True)
trusts = td[~td.org_code.isin([c.ENG_ALL, c.ENG_T1])].reset_index(drop=True)
assert not trusts.duplicated(['winter', 'org_code', 'date']).any()
print(trusts.shape, england.shape)
print({w: str(c.w0_monday(w).date()) for w in c.WINTERS})"""),
    ("md", "## Check 3: the trust-day table still adds up to England\n"
           "Check 2 tests the rows as parsed. This tests them again after I map and reshape them, because a trust can go missing "
           "in between: RYR was once blank for all of 2020-21 and check 2 could not see it. Sitrep measures must match "
           "exactly. Ambulance measures may be out by up to 10, the same allowance as check 2."),
    ("code", """key, measures = ['winter', 'date', 'measure'], list(c.MEASURE_RULES)
mine = trusts.melt(['winter', 'date'], measures, 'measure', 'mine').groupby(key).mine.sum(min_count=1)
eng = england[england.org_code == c.ENG_ALL].melt(['winter', 'date'], measures, 'measure', 'england').set_index(key).england
check = pd.concat([mine, eng], axis=1).dropna(how='all').reset_index()

# The limit depends on which file fed the measure, and that can change between winters, so I look it up in the map.
sources = mmap[['winter', 'measure', 'source']].drop_duplicates()
check = check.merge(sources, on=['winter', 'measure'], how='left', validate='many_to_one')
check['limit'] = check.source.map({'uec_sitrep': 0, 'ambulance': 10})
check['gap'] = (check.mine - check.england).abs()

# I ask for 'not within the limit' rather than 'over the limit': a blank on one side is neither, and must stop me too.
bad = check[~(check.gap <= check.limit)]
print(check.groupby('source').gap.agg(totals='size', not_exact=lambda g: int((g > 0).sum()), worst='max'))
assert bad.empty, f'{len(bad)} daily totals do not add up to England:\\n{bad.head(10)}'"""),
    ("code", """# Full weeks (all seven days) per winter, on England's bed count. Weeks before W0 exist in only some winters.
days = england[england.org_code == c.ENG_ALL].dropna(subset=['ga_occ']).groupby(['winter', 'week']).date.nunique()
full = days[days == 7].reset_index().pivot_table(index='winter', columns='week', values='date', aggfunc='size')
full.notna().astype(int).replace({1: '■', 0: '·'})"""),
    ("code", """# SaTH: days with a value, per measure and winter
tel = trusts[trusts.org_code == c.SATH]
tel.groupby('winter')[list(c.MEASURE_RULES)].count()"""),
    ("code", """for name, df in {'long_cells': long, 'measure_map': mmap, 'trust_day': trusts, 'england_day': england,
                 'sheet_inventory': inv.reset_index(), 'trust_sum_check': by_sheet.reset_index()}.items():
    df.to_parquet(c.SILVER / f'{name}.parquet', index=False)
    print(f'{name:16s} {df.shape}')"""),
])

# ---------------------------------------------------------------- 03
build("03_reconciliation_gate.ipynb", [
    ("md", "# 03 Reconciliation gate\n"
           "Nothing downstream gets written unless I can rebuild the published figures from the trust rows.\n\n"
           "The figures I test against, and where each was published:\n\n"
           "| Figure | Week | Published | Source |\n|---|---|---|---|\n"
           "| Flu patients in hospital, daily average | 23 to 29 Nov 2026 (W-1) | 3,834 | NHS England, 3 and 10 Dec 2026 |\n"
           "| ...of which in critical care | 23 to 29 Nov 2026 (W-1) | 139 | ITV News (PA), 3 Dec 2026 |\n"
           "| Same week in 2025 | 24 to 30 Nov 2025 (W-1) | 1,717 | ITV News (PA), 3 Dec 2026 |\n"
           "| ...of which in critical care | 24 to 30 Nov 2025 (W-1) | 69 | ITV News (PA), 3 Dec 2026 |\n"
           "| Flu patients in hospital, daily average | 30 Nov to 6 Dec 2026 (W0, the incident week) | 5,793 | NHS England, 10 Dec 2026 |\n\n"
           "NHS England's news releases: [3 December](https://www.england.nhs.uk/2026/12/early-flu-surge-sees-record-cases-as-nhs-urges-people-to-get-vaccinated/) "
           "and [10 December](https://www.england.nhs.uk/2026/12/huge-flu-jump-heaps-pressure-on-nhs/). The releases give the headline totals only; "
           "the critical care split and the 2025 comparison come from the Press Association copy carried by "
           "[ITV News](https://www.itv.com/news/2026-12-03/hospital-admissions-for-flu-double-compared-to-same-time-last-year).\n\n"
           "The 3 December file is no longer on the NHS England page; the 10 December file replaced it and the "
           "Internet Archive has no copy. I rebuild from the 10 December file. Each weekly file replaces the last and earlier days can be revised, "
           "so a mismatch here could mean a revision rather than a wrong definition; a match means the week was not "
           "revised enough to move the published figure."),
    ("code", HEAD),
    ("code", """trusts = pd.read_parquet(c.SILVER / 'trust_day.parquet')
england = pd.read_parquet(c.SILVER / 'england_day.parquet')
# 'Last week' on 3 December 2026 is W-1, 23 to 29 November. 'The same week' in 2025 is W-1 of 2025-26, 24 to 30 November.
# 'Last week' on 10 December 2026 is W0, 30 November to 6 December: the incident week.
w = [('2026-27', -1), ('2025-26', -1), ('2026-27', 0)]
for win, wk in w:
    d = trusts[(trusts.winter == win) & (trusts.week == wk)].date
    print(win, f'W{wk}:', d.min().date(), 'to', d.max().date(), d.nunique(), 'days')"""),
    ("code", """def weekly_mean(df, winter, week, cols):
    x = df[(df.winter == winter) & (df.week == week)]
    return x.groupby('date')[cols].sum(min_count=1).sum(axis=1).mean()

rows = []
for win, wk in w:
    rows += [
        {'winter': win, 'week': wk, 'definition': 'G&A + critical care, sum of trust rows', 'measure': 'all flu',
         'value': weekly_mean(trusts, win, wk, ['flu_ga', 'flu_cc'])},
        {'winter': win, 'week': wk, 'definition': 'critical care, sum of trust rows', 'measure': 'cc flu',
         'value': weekly_mean(trusts, win, wk, ['flu_cc'])},
        {'winter': win, 'week': wk, 'definition': 'G&A only, sum of trust rows', 'measure': 'all flu',
         'value': weekly_mean(trusts, win, wk, ['flu_ga'])},
        {'winter': win, 'week': wk, 'definition': 'G&A + critical care, ENGLAND (All Acute Trusts) row', 'measure': 'all flu',
         'value': weekly_mean(england[england.org_code == c.ENG_ALL], win, wk, ['flu_ga', 'flu_cc'])},
        {'winter': win, 'week': wk, 'definition': 'G&A + critical care, ENGLAND (Type 1 Acute Trusts) row', 'measure': 'all flu',
         'value': weekly_mean(england[england.org_code == c.ENG_T1], win, wk, ['flu_ga', 'flu_cc'])},
    ]
variants = pd.DataFrame(rows)
variants['rounded'] = variants.value.round().astype(int)
variants"""),
    ("code", """published = {('2026-27', -1, 'all flu'): 3834, ('2026-27', -1, 'cc flu'): 139,
             ('2025-26', -1, 'all flu'): 1717, ('2025-26', -1, 'cc flu'): 69,
             ('2026-27', 0, 'all flu'): 5793}
gate = variants[variants.definition.str.contains('sum of trust rows') & ~variants.definition.str.startswith('G&A only')].copy()
# I test only the figures that were published; the W0 critical care split was not.
gate = gate[[(r.winter, r.week, r.measure) in published for r in gate.itertuples()]].copy()
gate['published'] = [published[(r.winter, r.week, r.measure)] for r in gate.itertuples()]
assert len(gate) == len(published), 'a published figure has no rebuilt counterpart' 
gate['residual'] = gate.rounded - gate.published
gate"""),
    ("code", """assert (gate.residual == 0).all(), 'GATE FAILED: the published figures do not rebuild from the trust rows. Stop here.'
gate.to_parquet(c.GOLD / 'gate_flu_headline.parquet', index=False)
variants.to_parquet(c.GOLD / 'gate_flu_definition_variants.parquet', index=False)
print(f'Gate passed: all {len(gate)} published figures rebuild from trust rows, G&A plus critical care flu beds, all acute trusts.')"""),
    ("md", "## What the gate does and does not establish\n"
           "- The published headline is **G&A plus critical care** flu beds across **all acute trusts**. "
           "G&A alone gives a lower figure; the article has to say 'including critical care'.\n"
           "- The incident week itself (W0) rebuilds too, so the latest file has not revised it away from what NHS England published on 10 December. "
           "It can still be revised in the 17 December file.\n"
           "- 'Same week last year' means W-1 of 2025-26 (24 to 30 November 2025). That is the week alignment this "
           "pipeline uses, so the published comparison and mine agree on what 'same week' means.\n"
           "- It establishes that the trust rows I parse are the ones NHS England summed. It does not validate the "
           "trust returns themselves: the sitrep is management information with minimal validation."),
])

# ---------------------------------------------------------------- 04
build("04_sath_w0_ranking.ipynb", [
    ("md", "# 04 Where SaTH's incident week sits\n"
           "The Shrewsbury and Telford Hospital NHS Trust (SaTH) declared a critical incident across both its hospitals, the Royal "
           "Shrewsbury and the Princess Royal in Telford, on Tuesday 1 December 2026, and stood it down on Thursday 3 December "
           "([Shropshire Live, 1 Dec](https://www.shropshirelive.com/news/2026/12/01/shrewsbury-and-telford-hospitals-declare-critical-incident-due-to-severe-ae-demand/); "
           "[3 Dec](https://www.shropshirelive.com/news/2026/12/03/critical-incident-stood-down-at-shropshires-main-hospitals/); "
           "Shropshire Star, [1 Dec](https://www.shropshirestar.com/news/shropshire-hospital-trust-declares-critical-incident-9384997) and [3 Dec](https://www.shropshirestar.com/news/health/critical-incident-at-shropshire-hospitals-stood-down-but-still-incredibly-busy-9434122)). "
           "The trust cited severe pressure on urgent and emergency care, especially its emergency departments; local NHS leaders "
           "linked the demand to flu and other winter illnesses. The Star's reports put the declaration before 12:17 on 1 December "
           "and the stand-down before 09:07 on 3 December. The data here is trust-level, "
           "matching the incident's scope; its code in the data is RXW. "
           "That falls in W0 of 2026-27 (30 November to 6 December). I rank SaTH's W0 three ways:\n\n"
           "1. **Against SaTH's own weeks** in every winter.\n"
           "2. **Against every acute trust** in W0 2026, and in W0 of every winter pooled.\n"
           "3. **Against similar trusts**: the same week, trusts within 25% of SaTH's G&A bed base.\n\n"
           "Rules, set before I looked at any ranking:\n"
           "- Full weeks only: a rate needs all seven days of its inputs.\n"
           "- A trust-week is acute if it averages at least 100 G&A beds open. Handover rates need at least 50 handovers in the week.\n"
           "- Every rate is a ratio of weekly sums, and higher means more pressure. 'Worse than X%' counts ties as half.\n"
           "- Handovers changed definition in 2023-24, so the handover rate is compared only within the same definition. "
           "Diverts, closures and norovirus closures are zero for most trust-weeks, so I report them as counts, not ranks."),
    ("code", HEAD + "import matplotlib.pyplot as plt\nimport matplotlib.ticker as mtick"),
    ("code", """td = pd.read_parquet(c.SILVER / 'trust_day.parquet')
wk = c.trust_week(td)
wk.to_parquet(c.GOLD / 'trust_week.parquet', index=False)
acute = wk[wk.acute]
tel = acute[acute.org_code == c.SATH]
rates = list(c.RATES)
print(f'{len(acute):,} acute trust-weeks;', acute.org_code.nunique(), 'trusts;', len(tel), 'SaTH weeks')
w0 = tel[(tel.winter == '2026-27') & (tel.week == 0)].iloc[0]
print('SaTH W0 2026: mean G&A beds open', round(w0.ga_beds))"""),
    ("md", "## The days themselves\n"
           "What each date means: beds are an 8am snapshot on that day (UEC definitions). Handovers count ambulances that "
           "arrived at hospital that calendar day, midnight to midnight, by arrival time (Ambulance Collection guidance v1.9). "
           "Diverts and closures are submitted for the previous 24 hours (file notes). The ambulance guidance also says the "
           "latest day may be incomplete when first submitted and can be resubmitted for up to 14 days."),
    ("code", """d = td[(td.org_code == c.SATH) & (td.winter == '2026-27')].copy()
d['occupancy'] = d.ga_occ / d.ga_open
d['flu_beds'] = d.flu_ga + d.flu_cc
d['handovers'] = d.amb_v2_known
d['handover_60'] = d.amb_v2_over60 / d.amb_v2_known
d['day'] = d.date.dt.strftime('%a %d %b')
d[['day', 'week', 'ga_open', 'occupancy', 'ga_escalation_open', 'flu_beds', 'handovers', 'handover_60', 'diverts', 'closures', 'dv_closed']]"""),
    ("md", "## 1. Against SaTH's own weeks"),
    ("code", """own = []
for r in rates:
    hist = tel[r].dropna()
    if pd.isna(w0[r]):
        continue
    own.append({'rate': r, 'sath_w0_2026': w0[r], 'worse_than_own_weeks': c.share_worse_than(hist.drop(w0.name), w0[r]),
                'rank_of_own_weeks': f'{c.rank_worst_first(hist, w0[r])} of {len(hist)}',
                'own_median': hist.median(), 'own_worst': hist.max(),
                'winters': f"{tel.loc[hist.index, 'winter'].min()} to {tel.loc[hist.index, 'winter'].max()}"})
own = pd.DataFrame(own).set_index('rate')
own"""),
    ("code", """# SaTH at W0 in each winter, beside the national median for the same week
w0_all = acute[acute.week == 0]
by_winter = (w0_all.groupby('winter')[rates].median().add_suffix(' (median)')
             .join(tel[tel.week == 0].set_index('winter')[rates]))
by_winter[[col for r in rates for col in (r, f'{r} (median)')]]"""),
    ("md", "## 2. Against every acute trust"),
    ("code", """now = w0_all[w0_all.winter == '2026-27']
pooled = w0_all[w0_all.org_code != c.SATH]
nat = []
for r in rates:
    if pd.isna(w0[r]):
        continue
    v_now = now.set_index('org_code')[r].dropna()
    v_pool = pooled[r].dropna()
    nat.append({'rate': r, 'sath_w0_2026': w0[r],
                'rank_w0_2026': f'{c.rank_worst_first(v_now, w0[r])} of {len(v_now)}',
                'worse_than_trusts_w0_2026': c.share_worse_than(v_now.drop(c.SATH), w0[r]),
                'median_w0_2026': v_now.median(),
                'worse_than_all_w0_trust_weeks': c.share_worse_than(v_pool, w0[r]),
                'pooled_winters': f"{pooled.loc[v_pool.index, 'winter'].nunique()} winters, {len(v_pool)} trust-weeks"})
nat = pd.DataFrame(nat).set_index('rate')
nat"""),
    ("code", """# Counts rather than ranks: most trusts report zero on these in any given week
counts = ['diverts', 'closures', 'dv_closed']
print('SaTH W0 2026:', w0[counts].to_dict())
print('Acute trusts with any diverts in W0 2026:', int((now.diverts > 0).sum()), 'of', now.diverts.notna().sum())"""),
    ("md", "## 3. Against similar trusts\n"
           "Peers: acute trusts whose mean G&A beds open in W0 2026 is within 25% of SaTH's, and that reported at least "
           "50 handovers that week (so they run a type 1 emergency department at scale)."),
    ("code", """lo, hi = 0.75 * w0.ga_beds, 1.25 * w0.ga_beds
peers = now[now.ga_beds.between(lo, hi) & (now.amb_v2_known >= c.MIN_HANDOVERS)]
print(f'{len(peers)} trusts including SaTH, {lo:.0f} to {hi:.0f} G&A beds')
peer_tab = []
for r in rates:
    if pd.isna(w0[r]):
        continue
    v = peers.set_index('org_code')[r].dropna()
    peer_tab.append({'rate': r, 'sath_w0_2026': w0[r], 'rank_among_peers': f'{c.rank_worst_first(v, w0[r])} of {len(v)}',
                     'peer_median': v.median(), 'peer_max': v.max()})
peer_tab = pd.DataFrame(peer_tab).set_index('rate')
peer_tab"""),
    ("code", """peers.sort_values('handover_60_v2', ascending=False)[['org_code', 'org_name', 'ga_beds', 'occupancy', 'flu_per_100_beds', 'handover_60_v2', 'long_stay_21_per_100']]"""),
    ("md", "## Profile: which measure stands out\n"
           "One row per rate, three comparisons side by side. 'Worse than' is the share of the comparison set SaTH's W0 exceeds."),
    ("code", """profile = (own[['sath_w0_2026', 'worse_than_own_weeks', 'rank_of_own_weeks']]
           .join(nat[['rank_w0_2026', 'worse_than_trusts_w0_2026', 'worse_than_all_w0_trust_weeks']])
           .join(peer_tab[['rank_among_peers']]))
profile.index = [c.RATES[r][0] for r in profile.index]
profile.to_csv(c.GOLD / 'sath_w0_2026_profile.csv')
profile"""),
    ("md", "## Is the handover rate unusual for SaTH?\n"
           "If one measure stands out nationally, the next question is whether it stood out that week or every week."),
    ("code", """v2 = acute.dropna(subset=['handover_60_v2']).copy()
v2['national_rank'] = v2.groupby(['winter', 'week']).handover_60_v2.rank(ascending=False, method='min')
v2['trusts_that_week'] = v2.groupby(['winter', 'week']).handover_60_v2.transform('size')
t2 = v2[v2.org_code == c.SATH]
summary = t2.groupby('winter').agg(weeks=('week', 'size'), median_share=('handover_60_v2', 'median'),
                                   weeks_in_worst_5=('national_rank', lambda s: int((s <= 5).sum())),
                                   weeks_in_worst_10=('national_rank', lambda s: int((s <= 10).sum())),
                                   best_rank=('national_rank', 'min'), worst_rank=('national_rank', 'max'))
summary"""),
    ("code", """t2[t2.week.between(-1, 2)][['winter', 'week', 'handover_60_v2', 'national_rank', 'trusts_that_week']]"""),
    ("code", """# The older definition, for the record: SaTH's arrivals delayed over an hour, and its national rank, 2020-21 to 2022-23
v1 = acute.dropna(subset=['handover_60_v1']).copy()
v1['national_rank'] = v1.groupby(['winter', 'week']).handover_60_v1.rank(ascending=False, method='min')
v1[v1.org_code == c.SATH].groupby('winter').agg(weeks=('week', 'size'), median_share=('handover_60_v1', 'median'),
                                                 weeks_in_worst_10=('national_rank', lambda s: int((s <= 10).sum())))"""),
    ("md", "## The incident day\n"
           "Weekly rates smooth out a bad day. Daily rates on about 100 handovers are noisy, so I read these as an order, not a precise value."),
    ("code", """dd = td[td.amb_v2_known >= c.MIN_HANDOVERS].copy()
dd['handover_60'] = dd.amb_v2_over60 / dd.amb_v2_known
dd['national_rank'] = dd.groupby('date').handover_60.rank(ascending=False, method='min')
dd['trusts_that_day'] = dd.groupby('date').handover_60.transform('size')
tdays = dd[dd.org_code == c.SATH].copy()
tdays['rank_in_own_days'] = tdays.handover_60.rank(ascending=False, method='min')
print(len(tdays), 'SaTH days with 50+ handovers, 2023-24 to 2026-27')
tdays[(tdays.winter == '2026-27')][['date', 'amb_v2_known', 'handover_60', 'rank_in_own_days', 'national_rank', 'trusts_that_day']]"""),
    ("md", "## Chart: SaTH against all acute trusts, week by week\n"
           "Grey band: the middle half of acute trusts in that week, pooled across the earlier winters that have the measure. "
           "Thin lines: SaTH in each earlier winter. Dark line: SaTH in 2026-27, which so far has W-1 and W0."),
    ("code", """INK, INK2, GRID = '#191919', '#666666', '#e6e6e6'
BAND, MEDIAN, EARLIER, NOW = '#e9e9e9', '#9c9c9c', '#84b9f3', '#1757ac'
panels = [('occupancy', 'G&A bed occupancy', True), ('flu_per_100_beds', 'Flu patients per 100 G&A beds', False),
          ('handover_60_v2', 'Handovers over 60 minutes', True), ('long_stay_21_per_100', 'Patients in 21+ days, per 100 occupied beds', False)]
weeks = range(-1, 13)
fig, axes = plt.subplots(2, 2, figsize=(10, 7.2), sharex=True)
for ax, (r, label, pct) in zip(axes.flat, panels):
    earlier = acute[(acute.winter != '2026-27') & acute.week.isin(weeks)].dropna(subset=[r])
    q = earlier.groupby('week')[r].quantile([0.25, 0.5, 0.75]).unstack()
    ax.fill_between(q.index, q[0.25], q[0.75], color=BAND, lw=0, label='All acute trusts, middle half (earlier winters)')
    ax.plot(q.index, q[0.5], color=MEDIAN, lw=1, label='All acute trusts, median')
    first = True
    for win, g in tel[(tel.winter != '2026-27') & tel.week.isin(weeks)].dropna(subset=[r]).groupby('winter'):
        ax.plot(g.week, g[r], color=EARLIER, lw=1, label='SaTH, earlier winters' if first else None); first = False
    g = tel[(tel.winter == '2026-27')].dropna(subset=[r])
    ax.plot(g.week, g[r], color=NOW, lw=2.2, marker='o', ms=6, label='SaTH, 2026-27', zorder=5)
    ax.set_title(label, loc='left', fontsize=10.5, color=INK)
    ax.grid(axis='y', color=GRID, lw=0.8); ax.set_axisbelow(True)
    for s in ('top', 'right'): ax.spines[s].set_visible(False)
    for s in ('left', 'bottom'): ax.spines[s].set_color('#bdbdbd')
    ax.tick_params(colors=INK2, labelsize=9)
    if pct: ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
    ax.set_xticks([-1, 0, 2, 4, 6, 8, 10, 12]); ax.set_xticklabels(['W-1', 'W0', 'W2', 'W4', 'W6', 'W8', 'W10', 'W12'])
handover_ax = axes[1, 0]
y = w0['handover_60_v2']
handover_ax.annotate('Incident week', xy=(0, y), xytext=(1.6, y + 0.06), fontsize=9, color=INK,
                     arrowprops=dict(arrowstyle='-', color=INK2, lw=0.8))
h, l = axes[0, 0].get_legend_handles_labels()
fig.legend(h, l, loc='upper left', bbox_to_anchor=(0.01, 0.965), ncol=4, frameon=False, fontsize=9, labelcolor=INK, handlelength=1.6, columnspacing=1.4)
fig.suptitle('The Shrewsbury and Telford Hospital NHS Trust against all acute trusts, by week from 1 December',
             x=0.01, y=0.995, ha='left', fontsize=12, color=INK)
import textwrap
note = ('W0 = Monday-to-Sunday week containing 1 December. Weekly ratios of daily returns, which are management information with minimal validation. '
        'Earlier winters: 2020-21 to 2025-26 where the measure exists. Handovers: 2023-24 on only, as the definition changed; share of handovers '
        'with a known time. Acute trusts: 100+ G&A beds. Source: NHS England UEC Daily SitRep and Ambulance Collection, published 10 December 2026.')
fig.text(0.01, 0.005, textwrap.fill(note, 175), fontsize=7.5, color=INK2, ha='left', va='bottom')
fig.tight_layout(rect=(0, 0.06, 1, 0.93))
fig.savefig(c.GOLD / 'charts' / 'sath_vs_trusts_by_week.png', dpi=200, facecolor='white')
plt.show()"""),
    ("code", """# Second chart: every acute trust's handover rate in W0 2026, SaTH marked
v = now.dropna(subset=['handover_60_v2']).sort_values('handover_60_v2').reset_index(drop=True)
fig, ax = plt.subplots(figsize=(10, 2.6))
rng = np.random.default_rng(0)
jit = rng.uniform(-0.28, 0.28, len(v))
other = v.org_code != c.SATH
ax.scatter(v.handover_60_v2[other], jit[other], s=30, color='#b4b4b4', edgecolor='white', lw=0.8, zorder=2)
ax.scatter(v.handover_60_v2[~other], [0], s=70, color=NOW, edgecolor='white', lw=1.2, zorder=3)
ax.axvline(v.handover_60_v2.median(), color=MEDIAN, lw=1, zorder=1)
ax.annotate(f"SaTH {w0['handover_60_v2']:.0%}", xy=(w0['handover_60_v2'], 0), xytext=(w0['handover_60_v2'] - 0.015, 0.36), ha='right',
            fontsize=9, color=INK, arrowprops=dict(arrowstyle='-', color=INK2, lw=0.8))
ax.annotate(f'median {v.handover_60_v2.median():.0%}', xy=(v.handover_60_v2.median(), -0.42), xytext=(v.handover_60_v2.median() + 0.008, -0.42),
            fontsize=8.5, color=INK2, va='center')
ax.set_ylim(-0.5, 0.5); ax.set_yticks([])
ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0)); ax.tick_params(colors=INK2, labelsize=9)
for s in ('top', 'right', 'left'): ax.spines[s].set_visible(False)
ax.spines['bottom'].set_color('#bdbdbd')
ax.set_title(f'Share of ambulance handovers over 60 minutes, W0 2026 (30 Nov to 6 Dec), {len(v)} acute trusts',
             loc='left', fontsize=10.5, color=INK)
fig.text(0.01, 0.01, 'Each dot is a trust. Handovers with a known time; trusts with 50+ in the week. Source: NHS England Ambulance Collection, published 10 December 2026.',
         fontsize=7.5, color=INK2)
fig.tight_layout(rect=(0, 0.06, 1, 1))
fig.savefig(c.GOLD / 'charts' / 'handover_60_w0_2026_all_trusts.png', dpi=200, facecolor='white')
plt.show()"""),
    ("md", "## What this shows\n"
           "Figures from the tables above, W0 2026 (30 November to 6 December):\n\n"
           "- **One measure stands out: ambulance handovers.** 50% of handovers took over an hour, against a national median of 7%. "
           "SaTH was 2nd of 119 acute trusts and 1st of 38 similar-sized trusts.\n"
           "- **On beds, the week was ordinary.** G&A occupancy was 95%, exactly the national median (64th of 128). Escalation beds, "
           "long-stay patients and critical care occupancy were all at or below the middle. No diverts, closures or norovirus closures.\n"
           "- **Flu is high for SaTH, low for England.** 3.9 flu patients per 100 beds is SaTH's 4th highest of 95 weeks on record, "
           "but below the national median of 5.0 that week (88th of 128).\n"
           "- **The handover rate is SaTH's normal, at the high end.** It was the 4th worst of SaTH's 57 weeks since the definition "
           "changed in 2023-24, but SaTH was in England's worst ten trusts in 42 of those 57 weeks, and in the worst ten in 29 of 56 weeks "
           "under the older definition (2020-21 to 2022-23).\n"
           "- **The days were not ordinary.** On 1 December 66% of handovers took over an hour, and on 2 December 65%: SaTH's 4th and "
           "5th worst days of 399 since November 2023. On 3 December, the morning the incident was stood down, it was 26%.\n\n"
           "What this does not show: why. The sitrep has no staffing, discharge or ED-crowding measure beyond these, and the 3 December drop "
           "coincides with the stand-down; it does not show the stand-down caused it, or the reverse. Daily rates rest on about 100 handovers "
           "and the latest days can still be resubmitted."),
])

# ---------------------------------------------------------------- 05
build("05_claims_ledger.ipynb", [
    ("md", "# 05 Claims ledger\n"
           "Every figure in the article, recomputed from the Silver and Gold tables and compared with the text as written. "
           "If a figure in the draft changes, it changes here first. The notebook stops on any mismatch."),
    ("code", HEAD),
    ("code", """td = pd.read_parquet(c.SILVER / 'trust_day.parquet')
eng = pd.read_parquet(c.SILVER / 'england_day.parquet')
wk = pd.read_parquet(c.GOLD / 'trust_week.parquet')
gate = pd.read_parquet(c.GOLD / 'gate_flu_headline.parquet')
acute = wk[wk.acute]
now = acute[(acute.winter == '2026-27') & (acute.week == 0)]
w0 = now[now.org_code == c.SATH].iloc[0]
tel = acute[acute.org_code == c.SATH]
day = td[(td.org_code == c.SATH) & (td.winter == '2026-27')].set_index('date')
e26 = eng[(eng.org_code == c.ENG_ALL) & (eng.winter == '2026-27')]

def rank(series, x):
    return c.rank_worst_first(series, x)

# weekly handover ranks (2023-24 on) and daily handover ranks
v2 = acute.dropna(subset=['handover_60_v2']).copy()
v2['r'] = v2.groupby(['winter', 'week']).handover_60_v2.rank(ascending=False, method='min')
v1 = acute.dropna(subset=['handover_60_v1']).copy()
v1['r'] = v1.groupby(['winter', 'week']).handover_60_v1.rank(ascending=False, method='min')
dd = td[td.amb_v2_known >= c.MIN_HANDOVERS].copy()
dd['h'] = dd.amb_v2_over60 / dd.amb_v2_known
dd['national_rank'] = dd.groupby('date').h.rank(ascending=False, method='min')
tdays = dd[dd.org_code == c.SATH].copy()
tdays['own_rank'] = tdays.h.rank(ascending=False, method='min')
tdays = tdays.set_index('date')
as_full = now[(now.org_code != c.SATH) & (now.occupancy >= w0.occupancy) & now.handover_60_v2.notna()]
peers = now[now.ga_beds.between(0.75 * w0.ga_beds, 1.25 * w0.ga_beds) & (now.amb_v2_known >= c.MIN_HANDOVERS)]
worst10 = v2[v2.r <= 10].groupby('org_code').size()
d = pd.Timestamp
# national flu, full weeks only, for the record claim
ef = eng[(eng.org_code == c.ENG_ALL) & eng.flu_ga.notna()].assign(all_flu=lambda x: x.flu_ga + x.flu_cc.fillna(0))
flu_weeks = ef.groupby(['winter', 'week']).agg(days=('date', 'nunique'), mean=('all_flu', 'mean')).query('days == 7')
# the trust-sum check from notebook 02: cells that did not match their file's England total exactly
sum_check = pd.read_parquet(c.SILVER / 'trust_sum_check.parquet')
sum_check['not_exact'] = (sum_check.cells * (1 - sum_check.exact_share)).round().astype(int)"""),
    ("code", """claims = [
    # (claim as written, value from the tables, how it is rounded for the text)
    ('57 of 87 ambulances waited more than an hour (1 Dec)', f"{int(day.loc[d('2026-12-01'), 'amb_v2_over60'])} of {int(day.loc[d('2026-12-01'), 'amb_v2_known'])}", '57 of 87'),
    ('national flu, week to 29 Nov: 3,834', format(gate.query('winter == \"2026-27\" and week == -1 and measure == \"all flu\"').rounded.iloc[0], ','), '3,834'),
    ('...including 139 in critical care', str(gate.query('winter == \"2026-27\" and week == -1 and measure == \"cc flu\"').rounded.iloc[0]), '139'),
    ('same week of 2025: 1,717', format(gate.query('winter == \"2025-26\" and week == -1 and measure == \"all flu\"').rounded.iloc[0], ','), '1,717'),
    ('...69 in critical care', str(gate.query('winter == \"2025-26\" and week == -1 and measure == \"cc flu\"').rounded.iloc[0]), '69'),
    ('incident week national flu: 5,793 a day', f"{(e26[e26.week == 0].flu_ga + e26[e26.week == 0].flu_cc).mean():,.0f}", '5,793'),
    ('W-1 exists for beds in five winters', str(int(eng[(eng.org_code == c.ENG_ALL) & (eng.week == -1)].groupby('winter').ga_occ.count().eq(7).sum())), '5'),
    ('...and for flu in four', str(int(eng[(eng.org_code == c.ENG_ALL) & (eng.week == -1)].assign(f=lambda x: x.flu_ga + x.flu_cc).groupby('winter').f.count().eq(7).sum())), '4'),
    ('37 trusts closest in size (peers excluding SaTH)', str(len(peers) - 1), '37'),
    ('SaTH flu per 100 beds: 3.9', f'{w0.flu_per_100_beds:.1f}', '3.9'),
    ('of 95 weeks, only three were higher', f"{rank(tel.flu_per_100_beds, w0.flu_per_100_beds) - 1} higher of {tel.flu_per_100_beds.notna().sum()}", '3 higher of 95'),
    ('national median flu per 100 beds: 5.0', f'{now.flu_per_100_beds.median():.1f}', '5.0'),
    ('87 trusts had more flu per bed', str(int((now.flu_per_100_beds > w0.flu_per_100_beds).sum())), '87'),
    ('SaTH 88th of 128 on flu', f"{rank(now.flu_per_100_beds, w0.flu_per_100_beds)} of {now.flu_per_100_beds.notna().sum()}", '88 of 128'),
    ('SaTH occupancy 95%', f'{w0.occupancy:.0%}', '95%'),
    ('national median occupancy 95%', f'{now.occupancy.median():.0%}', '95%'),
    ('SaTH 64th of 128 on occupancy', f"{rank(now.occupancy, w0.occupancy)} of {now.occupancy.notna().sum()}", '64 of 128'),
    ('critical care occupancy rank (well below middle)', f"{rank(now.cc_occupancy, w0.cc_occupancy)} of {now.cc_occupancy.notna().sum()}", '108 of 124'),
    ('long-stay rank (well below middle)', f"{rank(now.long_stay_21_per_100, w0.long_stay_21_per_100)} of {now.long_stay_21_per_100.notna().sum()}", '110 of 128'),
    ('escalation beds rank (a little above middle)', f"{rank(now.escalation_share, w0.escalation_share)} of {now.escalation_share.notna().sum()}", '40 of 128'),
    ('no diverts, closures or norovirus closures in W0', f"{int(w0.diverts)} {int(w0.closures)} {int(w0.dv_closed)}", '0 0 0'),
    ('56 empty G&A beds at 8am on 1 Dec', str(int(day.loc[d('2026-12-01'), 'ga_open'] - day.loc[d('2026-12-01'), 'ga_occ'])), '56'),
    ('...the most of any day in the fortnight', str((day.ga_open - day.ga_occ).idxmax().date()), '2026-12-01'),
    ('342 of 683 handovers over an hour in W0', f"{int(w0.amb_v2_over60)} of {int(w0.amb_v2_known)}", '342 of 683'),
    ('national median handover share 7%', f'{now.handover_60_v2.median():.0%}', '7%'),
    ('SaTH 2nd of 119', f"{rank(now.handover_60_v2, w0.handover_60_v2)} of {now.handover_60_v2.notna().sum()}", '2 of 119'),
    ('ahead of all 37 trusts closest in size (1st of 38, SaTH included)', f"{rank(peers.handover_60_v2, w0.handover_60_v2)} of {len(peers)}", '1 of 38'),
    ('61 other trusts at least as full as SaTH', str(len(as_full)), '61'),
    ('...their median handover share 7%', f'{as_full.handover_60_v2.median():.0%}', '7%'),
    ('...36 of them under 10%', str(int((as_full.handover_60_v2 < 0.10).sum())), '36'),
    ('57 weeks since 2023-24', str(int((v2.org_code == c.SATH).sum())), '57'),
    ('42 of them in worst ten', str(int(((v2.org_code == c.SATH) & (v2.r <= 10)).sum())), '42'),
    ('26 in worst five', str(int(((v2.org_code == c.SATH) & (v2.r <= 5)).sum())), '26'),
    ('only two trusts in the worst ten more often', str(int((worst10 > worst10[c.SATH]).sum())), '2'),
    ('older definition: 29 of 56 weeks in worst ten', f"{int(((v1.org_code == c.SATH) & (v1.r <= 10)).sum())} of {int((v1.org_code == c.SATH).sum())}", '29 of 56'),
    ('incident week 4th worst of 57', f"{rank(v2[v2.org_code == c.SATH].handover_60_v2, w0.handover_60_v2)} of 57", '4 of 57'),
    ('1 Dec: 66%', f"{tdays.loc[d('2026-12-01'), 'h']:.0%}", '66%'),
    ('2 Dec: 66 of 102, 65%', f"{int(day.loc[d('2026-12-02'), 'amb_v2_over60'])} of {int(day.loc[d('2026-12-02'), 'amb_v2_known'])}, {tdays.loc[d('2026-12-02'), 'h']:.0%}", '66 of 102, 65%'),
    ('4th and 5th worst of 399 days', f"{int(tdays.loc[d('2026-12-01'), 'own_rank'])} and {int(tdays.loc[d('2026-12-02'), 'own_rank'])} of {len(tdays)}", '4 and 5 of 399'),
    ('on 2 Dec no trust with 50+ handovers had a higher share', str(int(tdays.loc[d('2026-12-02'), 'national_rank'])), '1'),
    ('...among trusts with 10+, only Wye Valley higher: 28 of 40', '; '.join(f"{r.org_name.split(' NHS')[0]}: {int(r.amb_v2_over60)} of {int(r.amb_v2_known)}" for r in td[(td.date == d('2026-12-02')) & (td.amb_v2_known >= 10) & (td.amb_v2_over60 / td.amb_v2_known > tdays.loc[d('2026-12-02'), 'h'])].itertuples()), 'Wye Valley: 28 of 40'),
    ('3 Dec: 27 of 105, 26%', f"{int(day.loc[d('2026-12-03'), 'amb_v2_over60'])} of {int(day.loc[d('2026-12-03'), 'amb_v2_known'])}, {tdays.loc[d('2026-12-03'), 'h']:.0%}", '27 of 105, 26%'),
    ('about 100 handovers a day (W0 mean)', f"{day[(day.index >= d('2026-11-30')) & (day.index <= d('2026-12-06'))].amb_v2_known.mean():.0f}", '98'),
    ('trust rows: 26,180 daily England totals checked', f"{int(sum_check.cells.sum()):,}", '26,180'),
    ('...112 did not match exactly', str(int(sum_check.not_exact.sum())), '112'),
    ('...all in older ambulance files, none by more than four handovers',
     f"{sorted(sum_check[sum_check.not_exact > 0].source.unique())} {sorted(sum_check[sum_check.not_exact > 0].winter.unique())} {int(sum_check.max_abs_diff.max())}",
     "['ambulance'] ['2022-23', '2023-24', '2024-25', '2025-26'] 4"),
    ("...this winter's files match exactly", str(int(sum_check[sum_check.winter == '2026-27'].not_exact.sum())), '0'),
    ('occupancy level with the national median (within 0.1 points)', str(bool(abs(w0.occupancy - now.occupancy.median()) < 0.001)), 'True'),
    ('a typical SaTH week since 2023-24: about one in three (median)', f"{v2[v2.org_code == c.SATH].handover_60_v2.median():.0%}", '36%'),
    ('Yeovil footnote: about 375 beds a day in 2022-23', str(int(round(td[(td.winter == '2022-23') & (td.org_code == 'RA4')].ga_open.mean() / 5) * 5)), '375'),
    ('5,793 the highest weekly flu figure since flu beds were first counted', f"{rank(flu_weeks['mean'], flu_weeks.loc[('2026-27', 0), 'mean'])} of {len(flu_weeks)}", '1 of 95'),
    ('the gate rebuilt all five published flu figures, incident week included', str(int((gate.residual == 0).sum())), '5'),
]
ledger = pd.DataFrame(claims, columns=['claim', 'computed', 'in_text'])
ledger['ok'] = ledger.computed == ledger.in_text
ledger"""),
    ("code", """ledger.to_csv(c.GOLD / 'claims_ledger.csv', index=False)
bad = ledger[~ledger.ok]
assert bad.empty, bad
print(len(ledger), 'claims checked, all match the text')"""),
    ("md", "Claims no notebook rebuilds: the dates, timing, scope and stated reasons of the critical incident (Shropshire Live and Shropshire Star, 1 and 3 December 2026), "
           "and the general statement that delayed handovers keep ambulances from other calls."),
])

# ---------------------------------------------------------------- 06
build("06_sensitivity.ipynb", [
    ("md", "# 06 Do the findings survive other reasonable rules?\n"
           "Notebook 04 ranks SaTH under rules I set before looking: a trust-week is acute with 100+ G&A beds open, "
           "a handover rate needs 50+ handovers, and peers are trusts within 25% of SaTH's G&A beds. They are choices. "
           "Here I rerun every ranking in the article under other reasonable choices and check whether the findings move.\n\n"
           "Alternatives:\n"
           "- **Acute trust:** 50, 75, 150 and 200 G&A beds.\n"
           "- **Handover minimum:** 20, 30, 75 and 100. The same constant sets the weekly minimum and the daily one, as in "
           "notebooks 04 and 05, so I vary them together.\n"
           "- **Peer band:** ±10% to ±50%.\n"
           "- Two combined variants, one looser and one stricter.\n\n"
           "The first row must match notebook 05's ledger exactly, or the grid is not measuring the same thing. "
           "I then assert the findings, not the exact numbers: a revised file can move a denominator without moving a finding."),
    ("code", HEAD),
    ("code", """td = pd.read_parquet(c.SILVER / 'trust_day.parquet')
wk_base = pd.read_parquet(c.GOLD / 'trust_week.parquet')   # written by notebook 04 under the as-built rules
ledger = pd.read_csv(c.GOLD / 'claims_ledger.csv', dtype=str).set_index('claim').computed
BASE = (c.MIN_GA_BEDS, c.MIN_HANDOVERS, 0.25)
D = pd.Timestamp


def day_rank(t, date, col):
    date = D(date)
    return int(t.loc[date, col]) if date in t.index else None


def rankings(min_beds, min_hand, band, td=td, wk=wk_base):
    \"\"\"Every rank-type claim in the article, under one set of rules. Same logic as notebook 05.
    The weekly sums do not depend on the rules, so I reapply only the three rule columns (c.apply_rules).\"\"\"
    wk = c.apply_rules(wk, min_beds, min_hand)
    acute = wk[wk.acute]
    now = acute[(acute.winter == '2026-27') & (acute.week == 0)]
    w0 = now[now.org_code == c.SATH].iloc[0]
    v2 = acute.dropna(subset=['handover_60_v2']).copy()
    v2['r'] = v2.groupby(['winter', 'week']).handover_60_v2.rank(ascending=False, method='min')
    v1 = acute.dropna(subset=['handover_60_v1']).copy()
    v1['r'] = v1.groupby(['winter', 'week']).handover_60_v1.rank(ascending=False, method='min')
    dd = td[td.amb_v2_known >= min_hand].copy()
    dd['h'] = dd.amb_v2_over60 / dd.amb_v2_known
    dd['nr'] = dd.groupby('date').h.rank(ascending=False, method='min')
    t = dd[dd.org_code == c.SATH].copy()
    t['own'] = t.h.rank(ascending=False, method='min')
    t = t.set_index('date')
    full = now[(now.org_code != c.SATH) & (now.occupancy >= w0.occupancy) & now.handover_60_v2.notna()]
    peers = now[now.ga_beds.between((1 - band) * w0.ga_beds, (1 + band) * w0.ga_beds) & (now.amb_v2_known >= min_hand)]
    w10 = v2[v2.r <= 10].groupby('org_code').size()
    tv2 = v2[v2.org_code == c.SATH]
    r = lambda col: c.rank_worst_first(now[col], w0[col])
    n = lambda col: int(now[col].notna().sum())
    return {
        'flu rank': r('flu_per_100_beds'), 'flu of': n('flu_per_100_beds'), 'flu median': round(now.flu_per_100_beds.median(), 1),
        'occupancy rank': r('occupancy'), 'occupancy of': n('occupancy'),
        'critical care rank': r('cc_occupancy'), 'long-stay rank': r('long_stay_21_per_100'), 'escalation rank': r('escalation_share'),
        'handover rank': r('handover_60_v2'), 'handover of': n('handover_60_v2'),
        'handover median': round(now.handover_60_v2.median(), 2),
        'peer handover rank': c.rank_worst_first(peers.handover_60_v2, w0.handover_60_v2), 'peers': len(peers),
        'others as full': len(full), 'as full under 10%': int((full.handover_60_v2 < 0.10).sum()),
        'weeks since 2023-24': len(tv2), 'in worst ten': int((tv2.r <= 10).sum()), 'in worst five': int((tv2.r <= 5).sum()),
        'trusts in worst ten more often': int((w10 > w10.get(c.SATH, 0)).sum()),
        'older definition, worst ten': int(((v1.org_code == c.SATH) & (v1.r <= 10)).sum()),
        'W0 rank of own weeks': c.rank_worst_first(tv2.handover_60_v2, w0.handover_60_v2),
        '1 Dec rank of own days': day_rank(t, '2026-12-01', 'own'), '2 Dec rank of own days': day_rank(t, '2026-12-02', 'own'),
        'own days': len(t), '2 Dec national rank': day_rank(t, '2026-12-02', 'nr'),
    }"""),
    ("code", """variants = [('as built: 100 beds, 50 handovers, ±25%', BASE)]
variants += [(f'acute = {b}+ beds', (b, BASE[1], BASE[2])) for b in (50, 75, 150, 200)]
variants += [(f'handover minimum {h}', (BASE[0], h, BASE[2])) for h in (20, 30, 75, 100)]
variants += [(f'peers ±{p:.0%}', (BASE[0], BASE[1], p)) for p in (0.10, 0.15, 0.20, 0.30, 0.40, 0.50)]
variants += [('looser: 75 beds, 30 handovers', (75, 30, BASE[2])), ('stricter: 150 beds, 100 handovers', (150, 100, BASE[2]))]
# convert_dtypes keeps whole numbers as integers; a day that drops out under a strict minimum is <NA>
grid = pd.DataFrame({name: rankings(*args) for name, args in variants}).T.convert_dtypes()
grid.to_csv(c.GOLD / 'sensitivity_grid.csv')
# I show only what differs from the as-built row, so the movement is what you see
moved = grid.ne(grid.iloc[0]).fillna(True).astype(bool)
pd.options.display.max_columns = None
grid.astype(object).where(moved | (grid.index == grid.index[0])[:, None], '·')"""),
    ("md", "## The as-built row reproduces the ledger\n"
           "If this fails, notebook 05 and this grid disagree about the rules, and nothing below means anything."),
    ("code", """# A single row across mixed columns comes back as floats; I turn whole numbers back into integers for the comparison
b = {k: int(v) if pd.notna(v) and float(v).is_integer() else v for k, v in grid.iloc[0].items()}
checks = {
    'SaTH 88th of 128 on flu': f"{b['flu rank']} of {b['flu of']}",
    'SaTH 64th of 128 on occupancy': f"{b['occupancy rank']} of {b['occupancy of']}",
    'SaTH 2nd of 119': f"{b['handover rank']} of {b['handover of']}",
    'ahead of all 37 trusts closest in size (1st of 38, SaTH included)': f"{b['peer handover rank']} of {b['peers']}",
    '61 other trusts at least as full as SaTH': str(b['others as full']),
    '42 of them in worst ten': str(b['in worst ten']),
    'only two trusts in the worst ten more often': str(b['trusts in worst ten more often']),
    'incident week 4th worst of 57': f"{b['W0 rank of own weeks']} of {b['weeks since 2023-24']}",
    '4th and 5th worst of 399 days': f"{b['1 Dec rank of own days']} and {b['2 Dec rank of own days']} of {b['own days']}",
    'on 2 Dec no trust with 50+ handovers had a higher share': str(b['2 Dec national rank']),
}
for claim, mine in checks.items():
    assert ledger[claim] == mine, (claim, ledger[claim], mine)
print(len(checks), 'ledger claims reproduced by the as-built row')"""),
    ("md", "## The findings, asserted across every variant\n"
           "- Handovers: SaTH stays in England's top two, and top two among peers.\n"
           "- Flu: SaTH stays below the national median per bed.\n"
           "- Occupancy: SaTH stays in the middle third.\n"
           "- Handovers are SaTH's normal: in the worst ten in most weeks since 2023-24, with at most two trusts there more often.\n"
           "- The incident week stays in SaTH's own worst five weeks.\n\n"
           "The daily ranks are the exception: a daily minimum of 100 handovers drops 1 December itself (87 handovers). "
           "I check those separately below."),
    ("code", """weekly = grid.drop(columns=[col for col in grid if 'Dec' in col or col == 'own days'])
assert (grid['handover rank'] <= 2).all(), 'SaTH left the top two nationally on handovers'
assert (grid['peer handover rank'] <= 2).all(), 'SaTH left the top two among peers on handovers'
assert (grid['flu rank'] > grid['flu of'] / 2).all(), 'SaTH rose above the national median on flu per bed'
assert grid['occupancy rank'].between(grid['occupancy of'] / 3, 2 * grid['occupancy of'] / 3).all(), 'occupancy left the middle third'
assert (grid['in worst ten'] > grid['weeks since 2023-24'] / 2).all() and (grid['trusts in worst ten more often'] <= 2).all()
assert (grid['W0 rank of own weeks'] <= 5).all()
print('All weekly findings hold under all', len(grid), 'variants.')"""),
    ("md", "## Worst-ten counts, allowing for weeks reported\n"
           "'Only two trusts appear in the worst ten more often' counts weeks. A trust that reported for fewer weeks has fewer chances, "
           "so I also rank by the share of each trust's own eligible weeks, and check the two rankings agree."),
    ("code", """v2 = wk_base[wk_base.acute].dropna(subset=['handover_60_v2']).copy()
v2['r'] = v2.groupby(['winter', 'week']).handover_60_v2.rank(ascending=False, method='min')
elig = v2.groupby('org_code').agg(weeks=('r', 'size'), worst_ten=('r', lambda s: int((s <= 10).sum())), name=('org_name', 'last'))
elig['share'] = elig.worst_ten / elig.weeks
sath = elig.loc[c.SATH]
above = elig[elig.share > sath.share]
print(int((elig.weeks == elig.weeks.max()).sum()), 'of', len(elig), 'trusts reported all', elig.weeks.max(), 'weeks; SaTH', sath.worst_ten, 'of', sath.weeks)
assert len(above) == 2 and set(above.index) == set(elig[elig.worst_ten > sath.worst_ten].index), 'share and count rankings disagree'
above.assign(share=above.share.round(2))"""),
    ("md", "## The 2 December national rank depends on the daily minimum\n"
           "The article says that among trusts with at least 50 handovers that day, none had a higher share than SaTH, and "
           "that among trusts with ten or more, only Wye Valley's was higher. This table shows why the threshold has to be stated."),
    ("code", """day2 = td[(td.date == D('2026-12-02')) & (td.amb_v2_known > 0)].copy()
day2['share'] = day2.amb_v2_over60 / day2.amb_v2_known
tel2 = day2.loc[day2.org_code == c.SATH, 'share'].iloc[0]
by_min = pd.DataFrame([{'minimum handovers that day': m,
                        'trusts': int((day2.amb_v2_known >= m).sum()),
                        'SaTH rank': int((day2[day2.amb_v2_known >= m].share > tel2).sum()) + 1}
                       for m in (1, 2, 10, 20, 40, 41, 50)]).set_index('minimum handovers that day')
print(day2[day2.share > tel2][['org_code', 'org_name', 'amb_v2_known', 'amb_v2_over60', 'share']].to_string(index=False))
by_min"""),
    ("code", """assert by_min.loc[50, 'SaTH rank'] == 1 and by_min.loc[10, 'SaTH rank'] == 2"""),
    ("md", "## The two parser decisions\n"
           "**RYR in 2020-21.** Two rows carry the code RYR ahead of the April 2021 Sussex merger, and I sum them. "
           "The only result that touches 2020-21 handover ranks is the older-definition count. I rerun it with RYR summed, "
           "left out, and split back into its two trusts."),
    ("code", """def v1_worst_ten(tdx):
    wk = c.trust_week(tdx)
    a = wk[wk.acute].dropna(subset=['handover_60_v1']).copy()
    a['r'] = a.groupby(['winter', 'week']).handover_60_v1.rank(ascending=False, method='min')
    t = a[a.org_code == c.SATH]
    return f"{int((t.r <= 10).sum())} of {len(t)}"

is_ryr = (td.winter == '2020-21') & (td.org_code == 'RYR')
lc = pd.read_parquet(c.SILVER / 'long_cells.parquet',
                     filters=[('winter', '==', '2020-21'), ('sheet', '==', 'Ambulance Arrivals and Delays'), ('org_code', '==', 'RYR')])
mm = pd.read_parquet(c.SILVER / 'measure_map.parquet')
metric = {r.measure: r.metric for r in mm[(mm.winter == '2020-21') & mm.measure.str.startswith('amb_v1')].itertuples()}
parts = []
for i, name in enumerate(lc.org_name.unique()):
    piv = lc[lc.org_name == name].pivot_table(index='date', columns='metric', values='value', aggfunc='sum')
    p = td[is_ryr].set_index('date').copy()
    num = p.select_dtypes('number').columns
    p[num] = p[num] / 2   # I halve the beds so each half is judged acute on its share; only the handover columns are its own
    for measure, col in metric.items():
        p[measure] = piv[col].reindex(p.index)
    p['org_code'] = f'RYR part {i + 1}'
    parts.append(p.reset_index())
ryr = pd.Series({'summed (as built)': v1_worst_ten(td),
                 'left out': v1_worst_ten(td[~is_ryr]),
                 'split into its two trusts': v1_worst_ten(pd.concat([td[~is_ryr]] + parts, ignore_index=True))},
                name='SaTH weeks in worst ten, older definition')
assert (ryr == ledger['older definition: 29 of 56 weeks in worst ten']).all()
ryr"""),
    ("md", "**The 2020-21 date row.** The 2020-21 G&A and critical care sheets carry a second date row above the one I use. "
           "It is partial: one date per pair of columns for the first seven days only (1 to 7 November 2020, one day earlier "
           "than the main row), and nothing after. The main row covers all 154 days and ends on 4 April 2021 like every other "
           "sheet that winter. The partial row cannot date the rest of the winter, so it is not a working alternative; at most "
           "it could relabel 2 to 8 November 2020 (W-4), a week no result here uses. I show the two rows rather than rerun."),
    ("code", """raw = pd.read_excel(c.BRONZE / 'uec_sitrep' / 'uec_sitrep_2020-21.xlsx', sheet_name='G&A beds', header=None).values
for row in (12, 13):
    dates = [pd.Timestamp(x).date() for x in raw[row] if c._is_date(x)]
    print(f'row {row}: {len(dates)} date cells, {dates[0]} to {dates[-1]}')"""),
    ("md", "## What this does and does not show\n"
           "It shows the article's rankings are not an artefact of the three thresholds or the two parser decisions. "
           "Exact denominators move with the acute-trust cut-off (121 to 130 trusts); positions do not. "
           "It does not test choices outside these ranges, a different week alignment, or the data itself: the sitrep is "
           "management information with minimal validation, and the incident days can still be revised."),
])

print("notebooks written to", NB)
