# GMP Reality Check

An educational tool comparing Indian IPO grey-market premiums (GMP) with actual listing-day performance.

**Not investment advice.** GMP is unofficial, unregulated, and can change within hours.

## Setup
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

pytest                         # run tests
streamlit run src/gmp_check/ui/Home.py
```

## Two data modes

The sidebar switch picks one database at a time; they are never mixed.

- **Demo (synthetic):** generated companies and numbers in `data/demo.db`, created
  automatically on first run (or with `python -m gmp_check.seed`).
- **Real data:** `data/real/real.db`, built from official NSE files you download by
  hand and GMP observations you record. It is gitignored because the source data
  can't be redistributed. See [docs/REAL_DATA.md](docs/REAL_DATA.md) for the
  selection rule, the GMP cutoff, the sources' terms and the steps:

```bash
python -m gmp_check.real.gmptoday                     # GMP from IPO GMP Today's CC BY 4.0 feed
python -m gmp_check.real.build --scope cohort --plan  # what is selected, which price files matter
python -m gmp_check.real.build --scope cohort         # validate and rebuild the Real database
python -m gmp_check.real.build --scope cohort --secondary-opens   # also fill missing opens from a verified source
python -m gmp_check.real.evaluate                     # coverage, then model vs GMP-only
```

## Importing a CSV

```bash
python -m gmp_check.ingest.import_csv path/to/file.csv --mode demo
```

`--mode` is required. The Real database refuses rows tagged synthetic, and every
GMP needs a `gmp_captured_at`. Column reference: `src/gmp_check/sources/csv_source.py`.

## Daily snapshot

```bash
python -m gmp_check.ingest.snapshot --mode demo --csv path/to/latest.csv
```

Safe to re-run: duplicate GMP snapshots are skipped and updates never null out
existing fields. Logs go to `data/logs/snapshot.log` (gitignored).

## Deploying

Streamlit Community Cloud, Demo data only: see [docs/DEPLOY.md](docs/DEPLOY.md).

See [CLAUDE.md](CLAUDE.md) for the formulas, rules and build order.
