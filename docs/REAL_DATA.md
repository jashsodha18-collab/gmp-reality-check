# Real data: pilot and evaluation cohort

The rules in this file were fixed on **2026-12-18 (IST)**, before any GMP value for
any IPO in scope was looked at. Changing them later means a new, dated revision.

## Status

The repository holds **no real IPO data**, and Claude did not collect any. Every
candidate source either prohibits automated collection or blocks automated
clients (see [Sources](#sources-and-their-terms)). Collection is therefore a manual
step: you download files that NSE offers for download, record GMP observations by
hand, and the code in `gmp_check.real` parses, validates and evaluates them locally.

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
| IPOWatch | GMP | robots.txt disallows its dated post paths and API; terms unread | No |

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

For the evaluation cohort, repeat steps 2 to 7 with `--scope cohort`.
