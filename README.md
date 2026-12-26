# Seven winters of UEC sitreps, aligned by week

On 1 December 2026 the Shrewsbury and Telford Hospital NHS Trust (SaTH) declared a critical incident across both its hospitals, the Royal Shrewsbury and the Princess Royal in Telford, citing severe pressure on urgent and emergency care; local NHS leaders linked the demand to flu and other winter illnesses. It was stood down on the morning of 3 December ([Shropshire Live, 1 Dec](https://www.shropshirelive.com/news/2026/12/01/shrewsbury-and-telford-hospitals-declare-critical-incident-due-to-severe-ae-demand/); [3 Dec](https://www.shropshirelive.com/news/2026/12/03/critical-incident-stood-down-at-shropshires-main-hospitals/); [Shropshire Star, 1 Dec](https://www.shropshirestar.com/news/shropshire-hospital-trust-declares-critical-incident-9384997); [3 Dec](https://www.shropshirestar.com/news/health/critical-incident-at-shropshire-hospitals-stood-down-but-still-incredibly-busy-9434122)). The sitrep is trust-level, which matches the incident's scope. Its code in the data is RXW. I want to know where that week sits: against SaTH's own earlier winters, against every other trust in the same week, and against similar trusts. That needs every winter of NHS England's Urgent and Emergency Care daily sitrep lined up on the same calendar point, which the published files do not do: each winter's collection starts on a different date.

This repository holds the files as downloaded, then parses, checks and aligns them, rebuilds the published headline before anything else is written, and ranks SaTH's week.

## Where SaTH's week sits

![SaTH against all acute trusts, by week from 1 December](data/gold/charts/sath_vs_trusts_by_week.png)

| In W0 2026 (30 Nov to 6 Dec) | SaTH | Nationally | Among 38 similar-sized trusts |
|---|---|---|---|
| Handovers over 60 minutes | 50% | 2nd of 119 (median 7%) | 1st |
| G&A bed occupancy | 95% | 64th of 128 (median 95%) | 18th |
| Flu patients per 100 G&A beds | 3.9 | 88th of 128 (median 5.0) | 26th |
| Patients in 21+ days, per 100 occupied beds | 13.3 | 110th of 128 (median 18.4) | 36th |
| Escalation beds, share of G&A beds | 3% | 40th of 128 | 15th |
| Adult critical care occupancy | 61% | 108th of 124 | 31st |

Rank 1 = most pressure. One measure stands out, ambulance handovers, and it is SaTH's normal: the trust was in England's worst ten in 42 of 57 weeks since the handover definition changed in 2023-24. The week was 4th worst of those 57. The days were worse: 66% and 65% of handovers took over an hour on 1 and 2 December, SaTH's 4th and 5th worst days of 399, before falling to 26% on 3 December, the morning the incident was stood down. Flu was SaTH's 4th highest week of 95 but below the national median. None of this shows why the incident was declared; see notebook 04 for what the data cannot show.

## The data layer

| Question | Result |
|---|---|
| Can I rebuild the published flu figures from the trust rows? | Yes, all five, with zero residual: 3,834 a day in the week to 29 November 2026 (139 in critical care), against 1,717 (69) in the same week of 2025; and 5,793 a day in the incident week, 30 November to 6 December 2026. They only rebuild as **G&A plus critical care** flu beds across **all acute trusts**; G&A alone gives 3,695 for the week to 29 November. Sources: NHS England news releases of [3 December](https://www.england.nhs.uk/2026/12/early-flu-surge-sees-record-cases-as-nhs-urges-people-to-get-vaccinated/) and [10 December 2026](https://www.england.nhs.uk/2026/12/huge-flu-jump-heaps-pressure-on-nhs/) for 3,834 and 5,793; [ITV News (PA), 3 December 2026](https://www.itv.com/news/2026-12-03/hospital-admissions-for-flu-double-compared-to-same-time-last-year) for 139, 1,717 and 69. |
| Do the trust rows add up to each file's ENGLAND row? | 99.57% of 26,180 sheet-column-days exactly. Every sitrep sheet matches; the gaps are in the ambulance handover files, at most 4 handovers on about 1 day in 20. |
| What does "same week" mean? | I anchor every winter on W0, the Monday-to-Sunday week containing 1 December. NHS England's "same week last year" for 2025 (24 to 30 November) is W-1 on that scheme, so the published comparison and mine agree. |
| Which weeks exist in every winter? | W0 onwards. W-1 exists for beds in five winters and for flu and handovers in four, so comparisons start at W0. |
| Is SaTH in every file? | Yes: every sheet, every winter, 2020-21 to 2026-27. |

## Running it

Python 3.10 or later: `pip install -r requirements.txt`.

`data/bronze` holds the files exactly as downloaded on 10 December 2026, with a SHA-256 and source URL for each in `data/bronze/manifest.tsv`. NHS England replaces the 2026-27 files every Thursday during winter, so a fresh download from those URLs will not match the manifest after 10 December; the committed copies are what every figure here was built from. `data/silver` is not committed: notebook 02 rebuilds it in about a minute and a half.

Run the notebooks in order from `notebooks/`, or all at once with `jupyter nbconvert --to notebook --execute --inplace notebooks/0*.ipynb`:

1. `01_bronze_manifest` recomputes every hash and stops if a file has changed since download.
2. `02_silver_tables` parses every sheet into one long table, checks it against itself, maps column labels to measures, and writes the trust-day table with week numbers.
3. `03_reconciliation_gate` rebuilds the published flu figures from trust rows. It stops if they do not reconcile.
4. `04_sath_w0_ranking` builds weekly rates per trust, ranks SaTH's W0 against its own weeks, all acute trusts and similar-sized trusts, looks at the incident days, and draws both charts.
5. `05_claims_ledger` recomputes every figure in the article and stops if any differs from the text.
6. `06_sensitivity` reruns every ranking under other reasonable rules (acute-trust cut-off 50 to 200 beds, handover minimum 20 to 100, peer band ±10% to ±50%) and the two parser decisions, and stops if a finding changes.

Shared parsers are in `src/common.py`; `src/build_notebooks.py` regenerates the notebooks.

### Revision check, 17 December 2026

NHS England's 17 December files replace the 2026-27 workbooks: UEC sitrep `Web-FIle-Timeseries-UEC-Daily-SitRep-56twA.xlsx` (545,832 bytes, SHA-256 `aff4518fedde2d2952586d7d6e594e74e89365db30c2f45a9491e9b648047fb3`) and ambulance collection `Web-File-Timeseries-Ambulance-Collection-72PKt1.xlsx` (389,293 bytes, SHA-256 `1d05c65cdb5edd336bece694711f670a6ef423ae35220ff2449c726956054e52`). I reran notebooks 01 to 06 on a copy with those two files in place. The gate still passes on all five published figures. Every ledger figure for 23 November to 6 December 2026 is unchanged; the claims that moved are counts that grow with the new week (7 to 13 December), such as weeks since 2023-24 (57 to 58) and days since November 2023 (399 to 406). The new ambulance file has three England totals that are not matched exactly, all on 12 December. `data/bronze` stays on the 10 December files the article was built from.

### Flu revision, 24 December 2026

The week to 13 December was first published as 5,699 flu patients a day, down from 5,793 the week before. The 24 December file (`Web-File-Timeseries-UEC-Daily-SitRep-Acute-Web-File-0h4P5.xlsx`, 901,523 bytes, SHA-256 `86dab5b488e29189b7eb92ea2ec46dd402b19120b91633b56afd08258110b9a2`) revises it to 5,853. NHS England's [data page](https://www.england.nhs.uk/statistics/statistical-work-areas/uec-sitrep/urgent-and-emergency-care-daily-situation-reports-2026-27/) puts the missing data down to a technical issue with the submission system.

`python src/compare_flu_revision.py` compares the two files trust by trust. Both are kept in `data/revisions`, because each weekly file replaces the last; its output is in `data/revisions/flu-revision-output.txt`.

- In the 17 December file the missing days are zeros, not blanks. Six trusts and 18 trust-days went from zero to a number, which is 95% of the revision.
- Three of those six also show zeros in the week to 6 December, and those have not been revised. So the 5,793 may be too low as well.
- Among the 107 of 133 trusts with flu patients on every day of both weeks, the average went from 5,528 to 5,490: close to flat.
- A zero can be real, mostly at small specialist trusts, and the files do not say which are missing returns.

`data/bronze` and the tables built from it are unchanged. The next section carries this through to the article's flu figures.

### Correction, 26 December 2026: the flu record

The first version of the article called 5,793 a day (30 November to 6 December 2026) "the highest weekly figure since flu beds were first counted in 2021". It should not be relied on, for two reasons:

- **It has been overtaken.** The next week is now 5,853, after the 24 December revision.
- **It may never have been the peak.** The week from 26 December 2022 is 5,441 in the file, but 37 trusts have zeros that week that look like missing returns. University Hospitals Birmingham is zero every day from 14 November to 29 December 2022, then 431 on 30 December.

NHS England also described 5,793 as the highest daily average for any week it had recorded, in its [10 December release](https://www.england.nhs.uk/2026/12/huge-flu-jump-heaps-pressure-on-nhs/). The ledger row for this claim (1 of 95 weeks) is still correct for the totals as filed, so I have left it as it was.

`python src/check_flu_zeros.py` tests this, after notebook 02 has built `data/silver`. Its output is in `data/revisions/flu-zeros-output.txt`. I call a zero suspect when the trust's typical count within 14 days either side, ignoring zeros, is 10 or more.

| Average flu patients a day, England | Week from 26 Dec 2022 | Week from 30 Nov 2026 |
|---|---|---|
| As filed | 5,441 | 5,793 |
| Suspect zeros filled, average of the nearest counts either side | 6,691 | 5,947 |
| Filled with the lower of the two, only within 7 days of a real count | 6,323 | 5,938 |
| Nothing filled: the 73 trusts with flu patients every day of both weeks | 4,793 | 3,712 |

The filled figures are estimates that depend on my rule. The direction is the same in every version except the totals as filed.

**SaTH's position holds.** It has no suspect zeros of its own. Its 3.9 per 100 beds and "only three of 95 weeks were higher" do not move. Its rank of 88th of 128 becomes 86th to 90th depending on the treatment (of 109 to 128 trusts), and the national median of 5.0 becomes 5.1 to 5.5. The ambulance handover findings come from a separate file and are not affected.

## Things the files do that the parser has to handle

- **Sheet layouts change every winter.** 2021-22 has adult and paediatric G&A sheets but no total, so I add the two. Core and escalation beds start in 2023-24. The date row sits in a different place in the 2020-21 G&A and critical care sheets, and in the newer ambulance files a group label row sits between the date and the column label. The measure map in notebook 02 shows which column fed which measure in every winter.
- **Ambulance handovers change definition.** To 2022-23 the sitrep counts arrivals by ambulance and delays over 60 minutes. From 2023-24 a separate collection counts all handovers, ED and non-ED, with the share over 60 minutes of those with a known time. I keep these as two measures (`amb_v1_*`, `amb_v2_*`) and do not join them into one series.
- **Mergers.** In 2022-23 Yeovil's code carries a footnote marker (`RA4*`); missing it made the trust rows about 375 beds short of the England total on 139 of 140 days. In 2020-21 two rows share the code RYR and take turns: Western Sussex is filled in to 28 March 2021 and University Hospitals Sussex from 29 March. I use whichever row is filled in, so RYR runs through the whole winter. Brighton and Sussex (RXH), the other half of the merger, keeps its own row to 28 March, so RYR is not like for like with later winters before then.

## Limits

- The 3 December 2026 file the headline came from has been replaced by the 10 December file and is not in the Internet Archive. The figures still rebuild exactly, so that week was not revised enough to move them, but I have not seen the original bytes.
- The sitrep is management information with minimal validation, in NHS England's description, and each weekly file replaces the last, so earlier days can change. The ambulance guidance allows corrections for up to 14 days. The latest week in any file is the least settled.
- Flu beds are beds occupied by patients with flu on the day, not admissions.
- Some zeros in the flu sheets look like missing returns, most of all in December 2022. National flu totals as filed can be too low, and comparisons between winters are affected. See the correction above.
- There are no flu figures for 2020-21; the flu sheet starts in 2021-22.
- The rules in notebook 04 (100+ G&A beds for an acute trust, 50+ handovers for a handover rate, peers within 25% of SaTH's bed base) were set before ranking, but they are choices. A different peer band changes the peer ranks, not the national ones. The 50-handover minimum is applied per week for weekly rates and per day for daily ranks, so the daily national ranks only cover trusts with 50+ handovers that day. On 2 December 2026 SaTH is first on that basis; with no minimum, Wye Valley (28 of 40) and a trust with a single handover rank above it. Notebook 06 reruns the rankings under 16 alternative rules: denominators move with the acute-trust cut-off (121 to 130 trusts), but SaTH's positions hold, and the handover, flu and occupancy findings hold in every variant.
- Daily handover rates rest on about 100 handovers a day at SaTH and are noisy. The ambulance guidance says the latest day may be incomplete when first submitted.
- The 2020-21 G&A and critical care sheets carry a second, partial date row above the one I use. It labels only the first seven days (1 to 7 November 2020, one day earlier than the main row) and nothing after. I use the full row nearest the column labels, which ends on 4 April 2021 like every other 2020-21 sheet. The choice could only affect 2 to 8 November 2020, a week no result here uses.
