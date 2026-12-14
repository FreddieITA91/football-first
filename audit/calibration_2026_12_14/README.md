# Calibration and price-check audit, 2026-12-14

Data: `Matches.csv` from github.com/xgabora/Club-Football-Match-Data-2000-2025 (football-data.co.uk
results and prices, bet365 and market maximum, plus ClubElo ratings and form). Leagues E0, I1, D1,
SP1, F1, N1 (and I2 where noted). Put the file next to the scripts, then:

    python -I prep.py            # m.pkl: de-margined prices, results, promoted flags, rounds
    python -I calib2.py          # m2.pkl: Shin and power de-margin; out-of-sample comparison
    python -I calib_eval.py      # decile tables vs the price, by band
    python -I goals_eval.py      # goal-market tables vs market-implied score matrix
    python -I goals_recal.py     # live recalibration on price-derived sides
    python -I pickcal.py         # 1X2 sides at 60-90%: Shin vs recalibrated
    python -I value_bt.py        # value rule at max and bet365 prices
    python -I patterns.py        # signals against the Shin price
    python -I ou.py              # over/under 2.5 signals
    python -I base_eval.py       # venue (base) model vs price, by disagreement

Results are in docs/daily_shadow.md, "Price markets read from the price".
