# GMP Reality Check

An educational tool that compares Indian IPO grey-market premiums (GMP) with actual listing-day performance.

## Stack
- Python 3.12, SQLite via SQLAlchemy 2.0
- Streamlit for UI, deployed on Streamlit Community Cloud
- pytest for tests
- httpx + BeautifulSoup for scrapers

## Formulas (see `src/gmp_check/analysis.py`)
- `implied_gain_pct = gmp / issue_price * 100`
- `actual_gain_pct = (listing_price - issue_price) / issue_price * 100` — computed for both `listing_open` and `listing_close`
- `error_pts = actual_gain_pct - implied_gain_pct`
- `direction_match`: True when both actual and implied are positive, or both are non-positive (0 counts as non-positive)
- Hit rate: share of IPOs whose GMP had the right direction

## Buckets
- Subscription (`total_x`): `<5x`, `5-20x`, `20-50x`, `50x+`
- Issue size (crore): `<100cr`, `100-500cr`, `500-2000cr`, `2000cr+`

## Data conventions
- Every stored timestamp is a **naive datetime in IST** (`gmp_check.clock.now_ist`). Never compare with UTC.
- **Reference GMP** (the one an IPO is judged by) = the latest observation available by the **end of the calendar day before listing, IST** (`select_reference_snapshot`, `prediction_cutoff`). Anything later can reflect the listing price and must never be used. No listing date yet → latest observation.
- Each GMP snapshot has a precision: `datetime` (exact) or `date` (day only, counted as of the end of that day). Observations at the latest moment that disagree make the GMP unverifiable (None).
- **Zero GMP is a value** (a 0% prediction); missing GMP is `None`. Never conflate them.
- Subscription is **partial** if captured before 17:00 IST on the close date; the UI says so because comparables use final subscription.

## Data modes
- **Demo** (`data/demo.db`): synthetic seed data only, auto-seeded on first boot, labelled "Demo (synthetic)" everywhere.
- **Real** (`data/real/real.db`): built only by `gmp_check.real.build` from official NSE files and attributed GMP observations. Never seeded. With `--secondary-opens` (rule revision 3), a listing-day open missing from NSE's files may come from a licensed source that republishes NSE's open, only while it agrees with NSE's files on every overlap (at least 5); such rows are tagged `secondary:` and every report shows results with NSE files only and with secondary opens.
- Each database is stamped with its mode (`meta` table). `init_db` refuses the wrong mode, `seed_db` refuses Real, and the importer refuses any record tagged synthetic (`seed:`, `fixture:`) in Real. Never mix the two or use synthetic rows to fill real gaps.
- The UI's sidebar switch (`?data=real|demo`) reads one database at a time.
- `data/real/` is gitignored: its contents can't be redistributed. Never commit it or show it on a public deployment without the right licences.
- `GMP_DATA_DIR` points a run at another data folder (for throwaway checks); tests always use temporary folders.
- Real-data rules (selection, exchange, cutoff, evaluation, source terms): `docs/REAL_DATA.md`. They were fixed before any GMP was viewed; change them only as a new dated revision.

## Comparable matching
For a target IPO with implied gain `g` (percent) and total subscription `s`:
```
distance = sqrt( ((Δg) / 5)^2 + ((Δ log1p(s)) / log1p(5))^2 )
```
- Universe: same segment, has a listing price, and **listed strictly before** the target's listing date (no future outcomes).
- Subscription unknown → distance uses the GMP term only. Never substitute a default subscription.
- Return up to `k = 20` past IPOs within `distance_cutoff = 2.0`, sorted ascending.

## Reality-adjusted estimate (`reality_adjusted`)
- median = implied + median(comparables' error); middle-50% range = implied + p25 / p75 error.
- Fewer than **10** comparables with the listing price → no estimate; the UI shows a small-sample warning.

## Accuracy metrics
- Hit rate with a Wilson 95% interval, always next to `share_listed_positive` (the hit rate of assuming every IPO gains).
- Median error = bias; median |error| ("typical miss") = magnitude. Mean error alone can cancel out.
- Spearman rank correlation of implied vs actual.
- Buckets with fewer than 10 IPOs are flagged as small samples.

## Validation
- `backtest` is a walk-forward test: each listed IPO's estimate is rebuilt from earlier listings only, then compared with the actual. Reports typical miss for raw GMP vs reality-adjusted, and middle-50% coverage (well calibrated ≈ 50%).
- Re-run it (Accuracy page or `backtest()`) after any change to matching, the cutoff or the estimate.

## Rules (binding on all code and copy)
- **Never fabricate data.** Missing fields stay `NULL`; the UI shows `N/A`.
- Fake data (seed, fixtures) uses obviously fictional company names (`Demo <Sector> 042`, `Fixture Alpha Ltd`), never names that could belong to a real company.
- Language stays **descriptive** ("historically, GMP overstated listing gains by X points"). No buy / sell / avoid / "should you invest" copy anywhere.
- Every GMP snapshot, subscription record and listing carries `source` and `captured_at` for provenance.
- Respect each source's terms. As checked on 2026-12-18, NSE prohibits automated collection, BSE and IPO Central block automated clients, and most GMP sites forbid scraping or copying (details in `docs/REAL_DATA.md`). Nothing fetches from them: NSE files are downloaded by hand and GMP is recorded by hand.
- The one automated source is **IPO GMP Today's CC BY 4.0 accuracy feed** (`gmp_check.real.gmptoday`): `/api/accuracy.json` only, at most once per IST day, after a `robots.txt` check, 1 request / second, tool-only User-Agent (no personal details), cached under `data/snapshots/gmptoday/{date}/` (gitignored), attributed "data: https://gmptoday.in". Any new automated source needs the same checks and a terms review first.
- Never infer a GMP from a listing price, and never record figures from a source whose terms forbid copying, even if they appear in search results.
- The import pilot checks the pipeline only; no accuracy claims come from it. With fewer than 10 eligible IPOs, report that instead of relaxing a rule.
- Disclaimer banner on every Streamlit page: "Educational / analytical tool. Not investment advice. GMP is an unofficial, unregulated price that can change within hours."

## Build order
1. Skeleton + schema
2. Fake seed data
3. Analysis module + tests ← **pause for user review here**
4. Streamlit UI (Home, Manual, Accuracy pages)
5. Source adapters: CSV, and the Real-data pipeline from hand-downloaded NSE files (automated scrapers ruled out by source terms)
6. Daily snapshot script
7. GitHub push + Streamlit Cloud deployment notes

## Local commands
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m gmp_check.seed                               # Demo database with synthetic data
pytest                                                 # run tests
streamlit run src/gmp_check/ui/Home.py
python -m gmp_check.real.build --scope pilot --plan    # what the pilot needs
python -m gmp_check.real.build --scope pilot           # validate + rebuild Real database
python -m gmp_check.real.evaluate                      # coverage + model vs GMP-only
```
