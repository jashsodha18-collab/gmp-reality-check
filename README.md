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

See [CLAUDE.md](CLAUDE.md) for the formulas, rules and build order.
