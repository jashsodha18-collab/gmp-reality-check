# Deploying on Streamlit Community Cloud

## What a deployment shows

Only **Demo (synthetic)** data. `data/` is gitignored, so the deployed app has no real
IPO data: it seeds the Demo database on first boot, and its **Real data** option shows
the "nothing imported yet" screen. Keep it that way:

- Real listing prices come from NSE, whose terms require a licence to redistribute.
- IPO GMP Today's figures are CC BY 4.0: anything shown from them needs the credit
  "data: https://gmptoday.in".
- On 16 Dec 2026 SEBI told exchanges, brokers and other regulated firms not to publish
  GMP or associate with sites that do (see `docs/REAL_DATA.md`). Read the circulars
  before showing real GMP to the public.

## Steps

1. Sign in at <https://share.streamlit.io> with the GitHub account that owns the repo.
2. Create an app from the repository `jashsodha18-collab/gmp-reality-check`:
   - Branch: `main`
   - Main file path: `src/gmp_check/ui/Home.py`
   - Advanced settings: Python **3.12** (the code needs 3.11 or later)
3. Deploy. `requirements.txt` installs the dependencies and, through its `-e .` line,
   the `gmp_check` package itself. No secrets are needed.

Every push to `main` redeploys the app.

## Check after deploying

- Home opens in **Demo (synthetic)** with the yellow demo banner and the disclaimer.
- The sidebar's **Real data** option shows "Real data: nothing imported yet".
- Accuracy renders its charts and the walk-forward section without errors.
