# GMP Reality Check

An educational tool comparing Indian IPO grey-market premiums (GMP) with actual listing-day performance.

**Not investment advice.** GMP is unofficial, unregulated, and can change within hours.

## Setup
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m gmp_check.seed       # creates data/gmp.db with fake seed data
pytest                         # run tests
streamlit run src/gmp_check/ui/Home.py
```

## Importing data

Import an IPO CSV once:

```bash
python -m gmp_check.ingest.import_csv path/to/file.csv
```

CSV column reference and required columns: see `src/gmp_check/sources/csv_source.py`.

## Daily snapshot

Log a new round of data from every configured source. Safe to re-run: duplicate
GMP snapshots are skipped, and updates never null out existing fields.

```bash
python -m gmp_check.ingest.snapshot --csv path/to/latest.csv
```

Add it to cron for a 6 PM daily run (example):

```cron
0 18 * * *  cd ~/gmp-reality-check && .venv/bin/python -m gmp_check.ingest.snapshot \
                --csv ~/Downloads/gmp_latest.csv >> data/logs/cron.out 2>&1
```

Logs go to `data/logs/snapshot.log` (gitignored).

See [CLAUDE.md](CLAUDE.md) for the formulas, rules and build order.
