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

## Comparable matching
For a target IPO with implied gain `g` (percent) and total subscription `s`:
```
distance = sqrt( ((Δg) / 5)^2 + ((Δ log1p(s)) / log1p(5))^2 )
```
- Return up to `k = 20` past IPOs within `distance_cutoff = 2.0`, sorted ascending.
- If the result has fewer than **10** rows, the UI shows a small-sample warning instead of a point estimate.

## Rules (binding on all code and copy)
- **Never fabricate data.** Missing fields stay `NULL`; the UI shows `N/A`.
- Language stays **descriptive** ("historically, GMP overstated listing gains by X points"). No buy / sell / avoid / "should you invest" copy anywhere.
- Every GMP snapshot, subscription record and listing carries `source` and `captured_at` for provenance.
- Scrapers respect `robots.txt`, rate-limit to **1 request / second**, send an identifiable User-Agent, and cache responses.
- Saved HTML snapshots live under `data/snapshots/{source}/{date}/` (gitignored). Fixtures for tests are copied explicitly into `tests/fixtures/snapshots/`.
- CSV import is the fallback whenever a source disallows scraping.
- Disclaimer banner on every Streamlit page: "Educational / analytical tool. Not investment advice. GMP is an unofficial, unregulated price that can change within hours."

## Build order
1. Skeleton + schema
2. Fake seed data
3. Analysis module + tests ← **pause for user review here**
4. Streamlit UI (Home, Manual, Accuracy pages)
5. Source adapters (CSV first; then Moneycontrol, exchange sites)
6. Daily snapshot script
7. GitHub push + Streamlit Cloud deployment notes

## Local commands
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m gmp_check.seed           # creates data/gmp.db with fake seed data
pytest                             # run tests
streamlit run src/gmp_check/ui/Home.py
```
