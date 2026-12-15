"""Predict whether a flight arrives 15+ minutes late, and test the model on data it has never seen.

Usage:  python model_delay.py            (prints a report and writes results_model.txt and web/model_coefs.json)
Reads:  data/nycflights13_*.csv and data/nycflights23_*.csv  (same files as make_web_dashboard.py)
Needs:  pip install duckdb pandas numpy scikit-learn

Question: using only what is known before departure (hour, weekday, month, airport, airline, and whether the
same aircraft's previous leg arrived late), how well can we rank flights by risk, and does a model fitted on
2013 still work on 2023?

Cleaning and the 'late' definition are identical to sql/02 and make_web_dashboard.py.
This is a predictive model. It shows association, not cause.
"""
import json
import sys
import warnings

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score

warnings.filterwarnings("ignore", category=FutureWarning)  # newer scikit-learn renames LogisticRegression's C
SPLIT_SEED, BOOT = 7, np.random.default_rng(11)
MIN_CARRIER = 500  # carriers with fewer flights in the training year are grouped as "Other"
con = duckdb.connect()


def load(tag):
    flights = f"data/nycflights{tag[2:]}_flights.csv"
    weather = f"data/nycflights{tag[2:]}_weather.csv"
    return con.execute(f"""
    WITH f AS (
      SELECT carrier, flight, tailnum, origin, dep_time, sched_dep_time, CAST(hour AS INT) AS h, month AS m,
             dep_delay, arr_delay, make_date(year, month, day) AS d, isodow(make_date(year, month, day)) AS w,
             (arr_delay >= 15)::INT AS late
      FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY year, month, day, carrier, flight, origin, dest,
                                         sched_dep_time ORDER BY rownames) AS rn
            FROM read_csv_auto('{flights}'))
      WHERE rn = 1 AND hour IS NOT NULL AND arr_delay IS NOT NULL),
    w AS (
      SELECT origin, make_date(year, month, day) AS wd, CAST(hour AS INT) AS wh,
             CASE WHEN MAX(visib) IS NULL OR MAX(precip) IS NULL OR MAX(wind_speed) IS NULL THEN 'unknown'
                  WHEN MAX(visib) >= 10 AND MAX(precip) = 0 AND MAX(wind_speed) < 15 THEN 'clear'
                  ELSE 'adverse' END AS wx
      FROM read_csv_auto('{weather}') GROUP BY 1, 2, 3),
    j AS (
      SELECT f.*, COALESCE(w.wx, 'unknown') AS wx FROM f LEFT JOIN w ON w.origin = f.origin AND w.wd = f.d AND w.wh = f.h)
    SELECT carrier, origin, h, m, w, d, late, wx,
           CASE WHEN tailnum IS NULL THEN 'none'
                WHEN LAG(arr_delay) OVER (PARTITION BY tailnum, d ORDER BY sched_dep_time, dep_time, flight) IS NULL
                     THEN 'none'
                WHEN LAG(arr_delay) OVER (PARTITION BY tailnum, d ORDER BY sched_dep_time, dep_time, flight) >= 15
                     THEN 'late' ELSE 'ok' END AS prev
    FROM j""").df().sort_values(["d", "origin", "h", "carrier", "late", "prev", "wx", "m", "w"], kind="mergesort").reset_index(drop=True)


class Design:
    """One-hot design matrix with a fixed set of categories (so coefficients can be exported and reused)."""

    def __init__(self, train, groups):
        self.groups = groups  # list of (name, column)
        self.carriers = set(train.carrier.value_counts()[lambda s: s >= MIN_CARRIER].index)
        self.levels = {}
        for name, col in groups:
            vals = self._col(train, col)
            self.levels[name] = sorted(vals.unique(), key=str)
        self.names = [f"{n}={v}" for n, _ in groups for v in self.levels[n]]

    def _col(self, df, col):
        if col == "carrier":
            return df.carrier.where(df.carrier.isin(self.carriers), "Other")
        return df[col].astype(str) if col != "h" else df[col]

    def matrix(self, df):
        cols = []
        for name, col in self.groups:
            s = self._col(df, col)
            for v in self.levels[name]:
                cols.append((s == v).to_numpy(dtype=np.float32))
        return np.column_stack(cols)


LADDER = [  # (label, feature groups)
    ("hour of day", [("hour", "h")]),
    ("+ weekday, month", [("hour", "h"), ("wday", "w"), ("month", "m")]),
    ("+ airport, airline", [("hour", "h"), ("wday", "w"), ("month", "m"), ("origin", "origin"), ("airline", "carrier")]),
    ("+ previous leg late?", [("hour", "h"), ("wday", "w"), ("month", "m"), ("origin", "origin"),
                              ("airline", "carrier"), ("prev", "prev")]),
    ("+ weather at departure", [("hour", "h"), ("wday", "w"), ("month", "m"), ("origin", "origin"),
                                ("airline", "carrier"), ("prev", "prev"), ("wx", "wx")]),
]
FINAL = 3  # the model offered in the web tool: everything a traveller or ops planner knows ahead, no weather


def fit_lr(X, y):
    return LogisticRegression(C=1.0, max_iter=400, solver="lbfgs").fit(X, y)


def boot_auc(y, p, n=100):
    idx = np.arange(len(y))
    out = []
    for _ in range(n):
        s = BOOT.choice(idx, len(idx))
        out.append(roc_auc_score(y[s], p[s]))
    return np.percentile(out, [2.5, 97.5])


def evaluate(train, test, title, report):
    ytr, yte = train.late.to_numpy(), test.late.to_numpy()
    report(f"\n{title}\n  train n={len(train):,} (late {ytr.mean():.2%})   test n={len(test):,} (late {yte.mean():.2%})")
    base = np.full(len(yte), ytr.mean())
    report(f"  {'model':26s} {'AUC':>6s} {'Brier':>7s} {'logloss':>8s}   (Brier of 'always predict the training rate' = "
           f"{brier_score_loss(yte, base):.4f})")
    final_p = None
    for i, (label, groups) in enumerate(LADDER):
        d = Design(train, groups)
        m = fit_lr(d.matrix(train), ytr)
        p = m.predict_proba(d.matrix(test))[:, 1]
        report(f"  {label:26s} {roc_auc_score(yte, p):6.3f} {brier_score_loss(yte, p):7.4f} {log_loss(yte, p):8.4f}")
        if i == FINAL:
            final_p = p
    # a flexible model on the same inputs, to see whether the straight-line (logistic) form is the limit
    groups = LADDER[FINAL][1]
    d = Design(train, groups)
    g = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, random_state=7).fit(d.matrix(train), ytr)
    pg = g.predict_proba(d.matrix(test))[:, 1]
    report(f"  {'gradient boosting, same inputs':26s} {roc_auc_score(yte, pg):6.3f} {brier_score_loss(yte, pg):7.4f} "
           f"{log_loss(yte, pg):8.4f}")
    lo, hi = boot_auc(yte, final_p)
    report(f"  final logistic model AUC 95% bootstrap interval: {lo:.3f} to {hi:.3f}")
    report(f"  calibration of the final model (mean predicted vs actual late rate, by risk decile):")
    q = pd.qcut(pd.Series(final_p).rank(method="first"), 10, labels=False)
    for k in range(10):
        s = q == k
        report(f"    decile {k + 1:2d}: predicted {final_p[s].mean():6.1%}   actual {yte[s].mean():6.1%}   n={s.sum():,}")
    return final_p, roc_auc_score(yte, final_p)


def day_split(df, seed):
    days = np.sort(df.d.drop_duplicates().to_numpy())
    held = set(np.random.default_rng(seed).choice(days, size=len(days) // 5, replace=False))
    return df[~df.d.isin(held)], df[df.d.isin(held)]


def repeat_auc(df, k=5):
    """Final model's held-out-days AUC over k different random day splits (day-to-day luck moves it by about a point)."""
    out = []
    for i in range(k):
        tr, te = day_split(df, 1000 + i)
        d = Design(tr, LADDER[FINAL][1])
        p = fit_lr(d.matrix(tr), tr.late.to_numpy()).predict_proba(d.matrix(te))[:, 1]
        out.append(roc_auc_score(te.late.to_numpy(), p))
    return out


def main():
    lines = []

    def report(s=""):
        print(s)
        lines.append(s)

    d13, d23 = load("2013"), load("2023")
    report("Delay-risk model: logistic regression on information known before departure")
    report("late = arrival delay >= 15 min. AUC 0.5 = coin flip, 1.0 = perfect ranking. Lower Brier/logloss is better.")

    # 1) in-year: hold out whole random days (not random flights) so same-day weather and disruptions cannot leak
    heldout_auc = {}
    for tag, df in (("2013", d13), ("2023", d23)):
        tr, te = day_split(df, SPLIT_SEED)
        evaluate(tr, te, f"A. {tag}: fitted on 80% of days, tested on the other 20% of days", report)
        reps = repeat_auc(df)
        heldout_auc[tag] = float(np.mean(reps))
        report(f"  final model, 5 other random day splits: AUC {min(reps):.3f} to {max(reps):.3f}, mean {np.mean(reps):.3f} "
               f"(the single split above is one draw; this spread is the honest uncertainty)")

    # 2) transfer: fit on 2013, test on 2023 (different airlines, schedules and post-pandemic operations)
    p, transfer_auc = evaluate(d13, d23, "B. FITTED ON 2013, TESTED ON 2023 (ten years later)", report)

    # what drifts: calibration-in-the-large and how much a quick refit helps
    report(f"\n  2013 model on 2023: predicted mean {p.mean():.1%} vs actual {d23.late.mean():.1%} "
           f"(2013 was a worse year for delays, so a 2013 model over-predicts)")

    # 3) final models for the web tool: fit on each full year
    out = {}
    for tag, df in (("2013", d13), ("2023", d23)):
        groups = LADDER[FINAL][1]
        d = Design(df, groups)
        m = fit_lr(d.matrix(df), df.late.to_numpy())
        out[tag] = {"intercept": float(m.intercept_[0]), "coef": {n: round(float(c), 6) for n, c in zip(d.names, m.coef_[0])},
                    "carriers": sorted(d.carriers), "base": float(df.late.mean()),
                    "auc_heldout": round(heldout_auc[tag], 3), "auc_transfer_from_2013": round(transfer_auc, 3)}
        # reference predictions straight from scikit-learn, so the browser version can be checked against them
        cases = [("EWR", "UA", 8, 1, 1, "ok"), ("JFK", "B6", 19, 5, 7, "late"), ("LGA", "DL", 6, 3, 10, "none"),
                 ("EWR", "EV" if tag == "2013" else "NK", 21, 4, 12, "late"), ("LGA", "AA", 13, 7, 4, "ok")]
        chk = pd.DataFrame(cases, columns=["origin", "carrier", "h", "w", "m", "prev"])
        pr = m.predict_proba(d.matrix(chk))[:, 1]
        out[tag]["check"] = [{"in": list(c), "p": round(float(x), 6)} for c, x in zip(cases, pr)]
        # strongest effects as odds ratios (versus the reference level of the same group, shown for context)
    for tag in ("2013", "2023"):
        c = out[tag]["coef"]
        top = sorted(((k, v) for k, v in c.items() if k.startswith("prev=")), key=lambda x: x[0])
        report(f"\n{tag} full-year model, previous-leg effect on the log-odds scale: " +
               ", ".join(f"{k} {v:+.2f}" for k, v in top))
        report(f"  => holding everything else equal, a late previous arrival multiplies the odds of being late by "
               f"{np.exp(c['prev=late'] - c['prev=ok']):.1f}x versus an on-time one")

    report("\nReading this: association only. The model ranks flights by risk, it does not say what causes delay.")
    open("results_model.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    json.dump(out, open("web/model_coefs.json", "w"), separators=(",", ":"))


if __name__ == "__main__":
    sys.exit(main())
