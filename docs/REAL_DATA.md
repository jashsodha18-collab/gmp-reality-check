# Real data: pilot and evaluation cohort

The rules in this file were fixed on **2026-12-18 (IST)**, before any GMP value for
any IPO in scope was looked at. Changing them later means a new, dated revision.

## Status

The repository holds **no real IPO data**; it lives only in the gitignored
`data/real/` and `data/snapshots/`. NSE prices come from files you download by hand
(NSE prohibits automated collection). GMP comes from hand-recorded observations and
from IPO GMP Today's CC BY 4.0 accuracy feed, the one source found that licenses
this use (see [Sources](#sources-and-their-terms)).

## Exchange rule

All prices and issue terms come from **NSE official records only**:

- **Issue terms** (company, NSE symbol, security type, final issue price, listing
  date): NSE's *Past Issues* list, downloaded as CSV from
  <https://www.nseindia.com/market-data/all-upcoming-issues-ipo> (Past Issues tab,
  **Download (.csv)**).
- **Listing-day opening price**: the open for the IPO's symbol on its listing date in
  NSE's Capital Market daily bhavcopy (NSE *All Reports* page, equities, CM
  bhavcopy). On listing day this is the price discovered in the special pre-open
  session.

An IPO that did not list on NSE is outside the cohort. BSE prices are never
substituted, so every price comes from the same exchange.

### Revision 3: 2026-12-18, about 19:00 IST, verified secondary opens

NSE offers no permitted automated download, so a listing-day open may also come
from a **secondary source that republishes NSE's own open**, under all of these
conditions:

- The source licenses this use, and states that the value is NSE's listing-day
  opening price.
- It is used only where no NSE file is held. An NSE file always wins.
- The IPO's listing date and issue price in the source equal NSE's official ones.
- On every IPO where both the source and an NSE file are held, the opens agree to
  the paisa, with at least 5 such checks. A single disagreement disables the
  source for every IPO.
- Each such open is stored with a `secondary:` source tag and its URL, and results
  are reported with official opens only and with secondary opens included.

The only source used so far is IPO GMP Today's CC BY 4.0 accuracy feed. When this
revision was written, its opens agreed with NSE's files on 11 of 11 overlapping
IPOs (7 main-board, 4 SME). Its issue prices matched NSE's for 72 of 72 cohort IPOs.
Its symbol-verified `performance.json` confirmed all 72 name-to-symbol matches and
the same 72 opens.

## Selection rule

- **Universe:** rows of the NSE Past Issues CSV whose security type is *Equity*
  (NSE main board), whose issue description is an initial public offer, and that
  have a listing date.
- **Excluded by rule:** SME, Debt, InvITs and REITs; further public offers; issues
  without a listing date.
- **Completed:** listing date on or before **2026-12-17**, the last full trading day
  before this rule was fixed.
- **Pilot:** the **10** most recent completed IPOs, ordered by listing date
  descending, then NSE symbol ascending. They are consecutive by construction.
- **Evaluation cohort:** every completed IPO in the universe listed from
  **2025-01-01** to **2026-12-17** inclusive. The pilot is its last 10.

IPOs stay in the pilot and the cohort whatever their GMP coverage. Missing GMP is
reported, never filled. The rule is applied by code (`gmp_check.real.selection`) to
the official file, not by hand.

### Revision 2: 2026-12-18, about 17:20 IST, before any GMP was viewed

The downloaded NSE file (`IPO-PastIssue-01-01-2025-to-17-12-2026.csv`) showed that
its *Issue Description* field gives the issue's makeup (*Fresh Issue*, *Offer for
sale*, both, *Issue Withdrawn*), not "IPO" versus "further public offer". The
"initial public offer" test above is therefore applied as: exclude descriptions
that name a further public offer, FPO or rights issue (none in this file).

- Rows that are not issues themselves, such as a "Special Withdrawal Option"
  window, have no listing date and drop out under the existing rule.
- If a symbol would be kept twice, the later row is excluded and flagged.
- **Known limitation:** an FPO by a company that listed before 2025 can't be
  recognised from this file. Check the pilot list by eye.

Nothing else in the rule changes.

## GMP observations

- **Unit:** INR per share. Zero is a real observation, kept distinct from missing.
- **Required for each observation:** NSE symbol, value, observation date or
  date-time in IST, precision (`date` or `datetime`), source name and source URL.
  Anything without these is unverifiable and counts as missing.
- **Reference GMP** (what an IPO is judged by): the latest observation available by
  the **end of the calendar day before listing, IST**. A date-only observation
  counts as of the end of its date. Observations dated on or after the listing date
  are cutoff violations and are excluded.
- Observations at the same latest moment that disagree make the GMP unverifiable
  (missing) until resolved.

## Formulas

- listing gain % = (listing-day opening price / final issue price − 1) × 100
- GMP-only prediction % = (GMP / final issue price) × 100
- error = listing gain − prediction

## Evaluation

Walk-forward, in listing-date order. Each IPO's estimate uses only its own reference
GMP (by the prior-day cutoff) and the outcomes of IPOs that listed strictly before
its listing date, which are known by that cutoff. The comparable rules are unchanged:
same segment, distance cutoff 2.0, at most 20 matches, no estimate below 10.
Subscription is not collected for this cohort, so matching uses GMP % only.

- **Eligible IPO:** has a final issue price, a listing-day open, a reference GMP, and
  at least 10 earlier comparables.
- Model and GMP-only **mean absolute error** are compared on the **same eligible
  IPOs** only.
- The report gives cohort size, coverage and missingness at every step.
- The pilot is for checking the import. No accuracy claim is made from it.
- If fewer than 10 IPOs are eligible, the report says the comparison is not
  possible. No rule is relaxed to get a result.

## Sources and their terms

Checked 2026-12-18. Terms can change; re-check before relying on this table.

| Source | Role | What its terms or robots.txt say | Used by Claude? |
|---|---|---|---|
| [NSE website](https://www.nseindia.com/static/nse-terms-of-use) | Official issue terms and prices | Terms (updated 15 Dec 2026) prohibit "systematic or automated data collection" including scraping and data extraction; content may not be copied or aggregated unless it is available for download; redistribution needs a licence from NSE Data & Analytics | No. You download the files NSE offers for download |
| BSE website | Not used | Terms page did not load; the site refuses automated clients (HTTP 403) | No |
| [InvestorGain](https://www.investorgain.com/article/disclaimer-and-privacy-statement/250/) | GMP | robots.txt allows AI input (not training); terms say no part may be copied, reproduced or republished | No |
| Chittorgarh | GMP | robots.txt blocks AI agents by name | No |
| [GMP IPO Watch](https://www.gmpipowatch.in/terms) | GMP | Terms (effective 8 Aug 2026) allow personal, non-commercial viewing and sharing; prohibit automated extraction and reproduction without written permission | No |
| IPO Central | GMP | Refuses automated clients (HTTP 403); terms unread | No |
| [IPOWatch](https://ipowatch.in/term-of-use) | GMP | Terms: "no part of the Site may be copied, reproduced … downloaded" | No |
| [IPO GMP Today](https://gmptoday.in/terms/) | GMP | robots.txt welcomes AI assistants that cite sources (`Claude-User` allowed). Text and data mining of the site is reserved, but its terms say "You may reuse the published figures and the API sample under CC-BY-4.0, with a link to https://gmptoday.in"; the API page adds "Use it anywhere, including commercially" | **Yes**: `/api/accuracy.json` only, fetched at most once a day after a robots check, with attribution |
| IPO GMP Today GitHub dataset | GMP before Aug 2026 | Stated CC BY 4.0 in its README, but rows have no observation date, and the history predates the site and comes from other trackers | No: timing can't be checked against the cutoff |
| [ipoguru.in](https://www.ipoguru.in/terms-conditions), [indiaipo.in](https://www.indiaipo.in/terms-conditions), [ipomarket.in](https://www.ipomarket.in/terms), [stockezee.com](https://www.stockezee.com/terms) | GMP | robots.txt allows AI agents, but terms forbid copying, reproducing or scraping content without written permission | No |
| ipogyani.com | GMP | No terms page; figures load from `/api/`, which robots.txt disallows for all agents | No |
| ipoji.com | GMP | No restriction found, but its IPO pages show no GMP figure | No |

Checked again on 2026-12-18 at about 18:30 IST, for the three pilot IPOs without
a GMP (GUJVICTORY, MEHTAHITEC, MILEGEARS): none of the permitted sources has a
dated observation by their cutoffs, so they stay missing. Figures for them do appear
on sites whose terms forbid copying; those were not recorded.

## Regulatory context

On 23 Nov 2026 SEBI warned that grey-market premiums are unofficial and unregulated
and said their publication may be discontinued. On 16 Dec 2026 it told exchanges,
brokers and other regulated firms not to publish GMP or associate with sites that do
(as summarised on IPO GMP Today's About page; read the circulars before deciding).
Weigh this, as well as data licences, before showing real GMP on a public deployment.

## Redistribution

Everything under `data/real/` is gitignored and must stay out of the public
repository. Do not show real values on a public deployment unless you hold the
right licence (NSE) and written permission (GMP source).

## Running the pilot

1. Download the NSE Past Issues CSV (security type *All* or *Equity*, a date range
   covering 2025-01-01 to 2026-12-17) and save it unchanged in `data/real/raw/`.
   NSE names it like `IPO-PastIssue-01-01-2025-to-17-12-2026.csv`; keep one such
   file there. Its name and file time are recorded with every issue price.
2. Print what else is needed:
   `python -m gmp_check.real.build --scope pilot --plan`
   It lists the pilot IPOs and the listing dates whose bhavcopy files you need.
3. Download the CM bhavcopy for each of those dates into
   `data/real/raw/nse_bhavcopy/` (zipped or unzipped CSV).
4. Record GMP observations in `data/real/gmp_observations.csv`, starting from
   `templates/gmp_observations.csv`.
5. Import and validate: `python -m gmp_check.real.build --scope pilot`. This
   rebuilds `data/real/real.db` from the raw files on every run, so fix data in the
   raw files, not in the database. Every problem (missing open, after-cutoff or
   conflicting GMP, duplicate, unparseable price) is listed, and the IPO is kept
   with that value missing.
6. Evaluate: `python -m gmp_check.real.evaluate`
7. In the app, choose **Real data** in the sidebar (or open `?data=real`).

For the evaluation cohort, repeat steps 2 to 7 with `--scope cohort`. Before step 5,
`python -m gmp_check.real.gmptoday` writes `data/real/gmp_observations_gmptoday.csv`
from the licensed feed; rows in your own `gmp_observations.csv` take precedence.

## Expansion status (2026-12-18, about 19:30 IST)

- **Price access checked:** NSE's terms prohibit automated collection and it offers no
  permitted automated download for non-members (its Extranet is for trading members;
  its research data is for accredited institutions; its EOD feed is paid). BSE refuses
  automated clients. So the 40 missing NSE files were not downloaded; rule revision 3
  was used instead.
- **Pilot:** 10 of 10 official issue prices and opens; 7 of 10 reference GMPs
  (2 zero); 0 eligible comparisons, as expected with at most 9 earlier IPOs.
- **Cohort:** 222 IPOs; 222 official issue prices; 75 listing-day opens (10 from NSE
  files, 65 verified secondary); 72 reference GMPs (7 zero); 150 IPOs without a GMP
  from a permitted source (everything before 17 Aug 2026, plus 3 in the pilot).
- **Walk-forward, NSE files only:** 0 eligible.
- **Walk-forward with verified secondary opens:** 36 eligible (the plan projected
  36). On those same 36 IPOs, mean absolute error was 5.53 pp for GMP alone and
  6.21 pp for the model; median 2.67 vs 2.78 pp; GMP alone was closer for 22, the
  model for 12, 2 tied; the actual open fell inside the model's middle-50% range
  64% of the time. **The model showed no edge over GMP alone on this cohort.**
  Descriptive only: one cohort, no significance test.
- **Spot-check (about 19:00 IST):** NSE's files for 28 Aug, 30 Sep, 5 Oct and
  23 Oct 2026 confirmed the four largest secondary listing gains exactly, to the
  paisa. The cross-check now covers 26 of 26 overlapping IPOs with no disagreement. Opens: 23 from NSE files,
  54 verified secondary. With NSE files only, 1 IPO is eligible; the comparison
  with secondary opens is unchanged, because the official opens equal the
  secondary ones.
- **To make every open official,** download the 36 remaining files listed in
  `data/real/bhavcopy_dates_needed_cohort.txt` and rebuild; NSE's files then replace
  the secondary opens and any disagreement is reported.
- **GMP before August 2026** would need a source that licenses it, for example
  written permission from one of the trackers above, or a licensed data provider.
