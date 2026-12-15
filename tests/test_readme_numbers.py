"""Every number the README states is checked against the committed result files.

These tests need no data download. They fail when the README says something the results do not support, and
they fail when a README sentence is edited without updating the check (so a claim cannot drift away silently).
`tests/test_reproduce.py` separately checks that the result files themselves can be rebuilt from the raw data.
"""
import csv
import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")


RESULTS = read("results.txt")
WEATHER = read("results_weather.txt")
COMPARE = read("results_compare_years.txt")
MODEL = read("results_model.txt")


def num(s):
    """'1,272' -> 1272.0; '-86' -> -86.0; '37.4%' -> 37.4"""
    return float(s.replace(",", "").replace("%", "").replace("x", ""))


def decimals(s):
    s = s.replace(",", "")
    return len(s.split(".")[1]) if "." in s else 0


def same(readme_text, value):
    """The README number, at the precision it was written, equals the result value (within one rounding step)."""
    return abs(num(readme_text) - value) <= 0.5 * 10 ** -decimals(readme_text) + 1e-6


def says(*fragments):
    """The README still contains this exact sentence fragment; returns the fragment for the caller to parse."""
    for f in fragments:
        assert f in README, f"README no longer contains {f!r}: update the check or the claim"
    return fragments[0] if len(fragments) == 1 else fragments


def block(text, marker):
    """Rows of the result block that starts at a line containing `marker` (up to the next blank line)."""
    start = text.index(marker)
    lines = text[start:].split("\n")[1:]
    out = []
    for line in lines:
        if not line.strip():
            if out:
                break
            continue
        out.append([c.strip() for c in line.split(" | ")])
    return out  # first row is the header


def table(text, marker):
    rows = block(text, marker)
    head = rows[0]
    return [dict(zip(head, r)) for r in rows[1:]]


def readme_numbers(pattern):
    m = re.search(pattern, README)
    assert m, f"README no longer matches {pattern!r}: update the check or the claim"
    return m.groups()


# ---------------------------------------------------------------- data-quality table and headline
def test_data_quality_table():
    counts = table(RESULTS, "[5] SELECT (SELECT COUNT(*) FROM raw_flights)")[0]
    spread = table(RESULTS, "[6] SELECT MIN(arr_delay)")[0]
    raw, kept = readme_numbers(r"Rows in file / kept \| ([\d,]+) / ([\d,]+)")
    assert num(raw) == num(counts["raw_rows"]) and num(kept) == num(counts["kept_rows"])
    for label, key in [("Completed flights", "completed"), ("Cancelled \\(proxy\\)", "cancelled_proxy"),
                       ("Departed, outcome unknown", "unknown_outcome"), ("Missing tail number", "missing_tailnum")]:
        (v,) = readme_numbers(rf"\| {label} \| ([\d,]+)")
        assert num(v) == num(counts[key]), label
    lo, hi, p99 = readme_numbers(r"Arrival delay range \| (-?[\d,]+) to ([\d,]+) minutes; 99th percentile (\d+)")
    assert (num(lo), num(hi), num(p99)) == (num(spread["min_delay"]), num(spread["max_delay"]), num(spread["p99_delay"]))


def test_headline_rate_and_median():
    row = table(RESULTS, "[7] SELECT COUNT(*) AS completed_flights")[0]
    rate, n, median = readme_numbers(r"\*\*([\d.]+)% of ([\d,]+) completed flights were delayed\*\* \(median flight arrived (\d+) minutes early\)")
    assert same(rate, num(row["delay_rate_pct"])) and num(n) == num(row["completed_flights"])
    assert float(median) == -num(row["median_arr_delay_min"])


def test_early_vs_later_and_hour_climb():
    slots = {r["slot"]: num(r["delay_rate_pct"]) for r in table(RESULTS, "[15] SELECT CASE WHEN sched_dep_hour <= 7")}
    early, later, ratio = readme_numbers(r"delayed ([\d.]+)% of the time against ([\d.]+)% later in the day \(([\d.]+)x\)")
    assert same(early, slots["early (<=7)"]) and same(later, slots["later (8+)"])
    assert abs(num(ratio) - slots["later (8+)"] / slots["early (<=7)"]) <= 0.06
    hours = {int(r["sched_dep_hour"]): num(r["delay_rate_pct"]) for r in table(RESULTS, "[9] SELECT sched_dep_hour")}
    (h21,) = readme_numbers(r"to ([\d.]+)% for the 9pm hour")
    assert same(h21, hours[21])
    assert max(hours, key=hours.get) == 21, "README calls 9pm the worst hour"


# ---------------------------------------------------------------- cascade and weather check
def test_cascade_counts_and_rates():
    rows = {r["prev_leg_arrived_late"]: r for r in table(RESULTS, "[14] WITH legs AS")}
    late, n_late, ok, n_ok = readme_numbers(r"late ([\d.]+)% of the time \(n = ([\d,]+)\), against ([\d.]+)% after an on-time arrival \(n = ([\d,]+)\)")
    assert same(late, num(rows["True"]["next_dep_late_pct"])) and num(n_late) == num(rows["True"]["next_legs"])
    assert same(ok, num(rows["False"]["next_dep_late_pct"])) and num(n_ok) == num(rows["False"]["next_legs"])
    # the weather file repeats the same two rates
    w = {r["prev_leg_arrived_late"]: r for r in table(WEATHER, "[7] SELECT prev_late")}
    assert w["True"]["next_dep_late_pct"] == rows["True"]["next_dep_late_pct"]


def test_weather_check():
    combos = table(WEATHER, "[9] SELECT COALESCE")
    clear = {r["prev_leg_arrived_late"]: r for r in combos if r["weather_prev_to_next"] == "clear -> clear"}
    adverse = {r["prev_leg_arrived_late"]: r for r in combos if r["weather_prev_to_next"] == "adverse -> adverse"}
    pairs = table(WEATHER, "[8] SELECT COUNT(*) AS pairs_total")[0]
    n_clear, n_pairs = readme_numbers(r"n = ([\d,]+) of ([\d,]+) pairs\)")
    assert num(n_clear) == num(clear["True"]["next_legs"]) + num(clear["False"]["next_legs"])
    assert num(n_pairs) == num(pairs["pairs_total"])

    ci = {r["prev_leg_arrived_late"]: r for r in table(WEATHER, "[10] WITH s AS")}
    p1, l1, h1, p0, l0, h0 = readme_numbers(r"the gap is still ([\d.]+)% \(CI ([\d.]+)-([\d.]+)\) vs ([\d.]+)% \(CI ([\d.]+)-([\d.]+)\)")
    for got, key, col in [(p1, "True", "pct"), (l1, "True", "ci_low"), (h1, "True", "ci_high"),
                          (p0, "False", "pct"), (l0, "False", "ci_low"), (h0, "False", "ci_high")]:
        assert same(got, num(ci[key][col])), (key, col)

    ratio_clear, ratio_all = readme_numbers(r"a ([\d.]+)x ratio against ([\d.]+)x overall")
    assert same(ratio_clear, num(clear["True"]["next_dep_late_pct"]) / num(clear["False"]["next_dep_late_pct"]))
    all_rows = {r["prev_leg_arrived_late"]: r for r in table(RESULTS, "[14] WITH legs AS")}
    assert same(ratio_all, num(all_rows["True"]["next_dep_late_pct"]) / num(all_rows["False"]["next_dep_late_pct"]))

    a1, a0, b1, b0 = readme_numbers(r"clear to clear ([\d.]+)% vs ([\d.]+)%; adverse to adverse ([\d.]+)% vs ([\d.]+)%")
    assert same(a1, num(clear["True"]["next_dep_late_pct"])) and same(a0, num(clear["False"]["next_dep_late_pct"]))
    assert same(b1, num(adverse["True"]["next_dep_late_pct"])) and same(b0, num(adverse["False"]["next_dep_late_pct"]))

    # "In every weather combination the late-arrival group was at least 2x as likely to depart late"
    says("In every weather combination the late-arrival group was at least 2x as likely to depart late")
    by = {}
    for r in combos:
        by.setdefault(r["weather_prev_to_next"], {})[r["prev_leg_arrived_late"]] = num(r["next_dep_late_pct"])
    assert all(v["True"] / v["False"] >= 2 for v in by.values()), by

    # "ratio 2.5x to 5.8x" across the six carriers with enough pairs
    lo, hi = readme_numbers(r"\(ratio ([\d.]+)x to ([\d.]+)x\)")
    carriers = [num(r["ratio"]) for r in table(WEATHER, "[11] WITH s AS")]
    assert len(carriers) == 6, "README says six carriers"
    assert same(lo, min(carriers)) and same(hi, max(carriers))


# ---------------------------------------------------------------- airlines, calendar, airports
def airlines():
    return {r["airline"]: r for r in table(RESULTS, "[8] WITH per_airline AS")}


def test_airline_rates_and_intervals():
    a = airlines()
    xr, xlo, xhi = readme_numbers(r"ExpressJet \(([\d.]+)%, 95% CI ([\d.]+)-([\d.]+)\)")
    assert same(xr, num(a["ExpressJet"]["delay_rate_pct"])) and same(xlo, num(a["ExpressJet"]["ci_low_pct"])) and same(xhi, num(a["ExpressJet"]["ci_high_pct"]))
    tr, tlo, thi = readme_numbers(r"AirTran \(([\d.]+)%, CI ([\d.]+)-([\d.]+)\)")
    assert same(tr, num(a["AirTran"]["delay_rate_pct"])) and same(tlo, num(a["AirTran"]["ci_low_pct"])) and same(thi, num(a["AirTran"]["ci_high_pct"]))
    d, u, v = readme_numbers(r"Delta \(([\d.]+)%\), US Airways \(([\d.]+)%\) and Virgin America \(([\d.]+)%\)")
    assert same(d, num(a["Delta"]["delay_rate_pct"])) and same(u, num(a["US Airways"]["delay_rate_pct"])) and same(v, num(a["Virgin America"]["delay_rate_pct"]))
    # most and least delayed named in the README really are the top two and bottom three
    order = sorted(a, key=lambda k: num(a[k]["delay_rate_pct"]), reverse=True)
    assert order[:2] == ["AirTran", "ExpressJet"] and set(order[-3:]) == {"Delta", "US Airways", "Virgin America"}


def test_interval_claims():
    a = airlines()
    low = lambda k: num(a[k]["ci_low_pct"])
    high = lambda k: num(a[k]["ci_high_pct"])
    says("their intervals overlap, so they cannot be ranked against each other")
    trio = ["Delta", "US Airways", "Virgin America"]
    for x in trio:
        for y in trio:
            assert low(x) <= high(y), f"{x} and {y} intervals do not overlap"
    says("ExpressJet vs Delta is a clear gap (intervals nowhere near)")
    assert low("ExpressJet") > high("Delta")


def test_cancellation_proxy():
    rows = {r["airline"]: num(r["cancelled_proxy_pct"]) for r in table(RESULTS, "[16] SELECT airline, COUNT(*) AS scheduled")}
    e, x, n, d = readme_numbers(r"Endeavor ([\d.]+)%, ExpressJet ([\d.]+)%, Envoy ([\d.]+)%, against ([\d.]+)% for Delta")
    assert same(e, rows["Endeavor"]) and same(x, rows["ExpressJet"]) and same(n, rows["Envoy"]) and same(d, rows["Delta"])
    assert max(rows, key=rows.get) == "Endeavor"


def test_worst_and_best_slots_months_airports():
    cells = table(RESULTS, "[13] SELECT isodow(flight_date)")
    worst = max(cells, key=lambda r: num(r["delay_rate_pct"]))
    best = min(cells, key=lambda r: num(r["delay_rate_pct"]))
    assert (worst["iso_weekday"], worst["part_of_day"]) == ("4", "4 evening (19+)"), "README: Thursday evening"
    assert (best["iso_weekday"], best["part_of_day"]) == ("7", "1 morning (<9)"), "README: Sunday morning"
    wv, bv = readme_numbers(r"Thursday evening\*\* \(([\d.]+)% delayed\); best: Sunday morning \(([\d.]+)%\)")
    assert same(wv, num(worst["delay_rate_pct"])) and same(bv, num(best["delay_rate_pct"]))

    months = table(RESULTS, "[12] WITH monthly AS")
    wm = max(months, key=lambda r: num(r["delay_rate_pct"]))
    bm = min(months, key=lambda r: num(r["delay_rate_pct"]))
    assert wm["month"].startswith("2013-12") and bm["month"].startswith("2013-09")
    wmv, bmv = readme_numbers(r"Worst month: December\*\* \(([\d.]+)%\); \*\*best: September\*\* \(([\d.]+)%\)")
    assert same(wmv, num(wm["delay_rate_pct"])) and same(bmv, num(bm["delay_rate_pct"]))

    ap = {r["origin"]: num(r["delay_rate_pct"]) for r in table(RESULTS, "[10] SELECT origin, COUNT(*) AS flights")}
    e, j, l = readme_numbers(r"EWR ([\d.]+)%, JFK ([\d.]+)%, LGA ([\d.]+)%")
    assert same(e, ap["EWR"]) and same(j, ap["JFK"]) and same(l, ap["LGA"])


# ---------------------------------------------------------------- 2013 vs 2023
NUM = re.compile(r"\d[\d,]*\.?\d*")


def numbers_in(cell):
    return [n.replace(",", "").rstrip(".") for n in NUM.findall(cell)]


def test_year_table_matches_comparison_output():
    section = README.split("## Does it still hold? 2013 vs 2023")[1].split("What held:")[0]
    rows = [l for l in section.split("\n") if l.startswith("|") and not l.startswith("|---") and "2013 | 2023" not in l]
    assert len(rows) == 8, f"expected 8 table rows, found {len(rows)}"
    compare = {}
    for line in COMPARE.split("\n"):
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) == 3:
            compare[parts[0]] = parts[1:]
    label_map = {  # README row label -> result-file metric name
        "Completed flights": "completed flights",
        "Delay rate (arrival 15+ min late)": "delay rate",
        "Late before 8 am / from 8 am": None,
        "Worst / best month": None,
        "Worst scheduled hour": "worst scheduled hour",
        "EWR / JFK / LGA": "by airport",
        "Late-in, late-out (all pairs)": "cascade, all pairs",
        "Late-in, late-out (clear weather at both ends)": "cascade, clear weather at both departures",
    }
    for line in rows:
        label, c13, c23 = [c.strip() for c in line.strip("|").split("|")]
        assert label in label_map, f"new table row {label!r}: add it to this check"
        if label == "Late before 8 am / from 8 am":
            exp = [(compare["late before 8am"][i], compare["late 8am and after"][i]) for i in (0, 1)]
            got = [numbers_in(c13), numbers_in(c23)]
            for g, (a, b) in zip(got, exp):
                assert g == [x.rstrip("%") for x in (a, b)], (label, g, a, b)
            continue
        if label == "Worst / best month":
            for i, cell in enumerate((c13, c23)):
                w, b = compare["worst month"][i], compare["best month"][i]
                want = [re.search(r"\(([\d.]+)%\)", w).group(1), re.search(r"\(([\d.]+)%\)", b).group(1)]
                assert [n for n in numbers_in(cell)] == want, (label, cell, want)
            continue
        for i, cell in enumerate((c13, c23)):
            want = Counter(numbers_in(compare[label_map[label]][i]))
            got = Counter(numbers_in(cell))
            assert not (got - want), f"{label}: README says {dict(got - want)} which the comparison output does not contain"


def test_year_prose_claims():
    rows = {}
    for line in COMPARE.split("\n"):
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) == 3:
            rows[parts[0]] = parts[1:]
    r = lambda k, i: num(rows[k][i].rstrip("%"))
    g13, g23 = readme_numbers(r"the gap narrowed from ([\d.]+)x to ([\d.]+)x")
    assert same(g13, r("late 8am and after", 0) / r("late before 8am", 0))
    assert same(g23, r("late 8am and after", 1) / r("late before 8am", 1))
    n_rows, = readme_numbers(r"EWR, JFK and LGA, ([\d,]+) rows")
    from fetch_data import EXPECTED_ROWS  # imported late so the other tests do not need it
    assert num(n_rows) == EXPECTED_ROWS["nycflights23_flights.csv"]
    # 2023 airline spot figures: "Frontier 37.6% on only 1,218 flights, JetBlue 31.4%, down to Republic 13.7%"
    fr, fn, jb, rp = readme_numbers(r"Frontier ([\d.]+)% on only ([\d,]+) flights, JetBlue ([\d.]+)%, down to Republic ([\d.]+)%")
    block23 = COMPARE.split("Airlines 2023")[1].split("\n\n")[0].split("\n")[1:]
    air23 = {l.split(" | ")[0].strip(): l.split(" | ") for l in block23 if l.strip()}
    assert same(fr, num(air23["F9"][2])) and num(fn) == num(air23["F9"][1])
    assert same(jb, num(air23["B6"][2])) and same(rp, num(air23["YX"][2]))
    assert max(air23, key=lambda k: num(air23[k][2])) == "F9" and min(air23, key=lambda k: num(air23[k][2])) == "YX"


# ---------------------------------------------------------------- model section
def model_blocks():
    a13 = MODEL.split("A. 2013:")[1].split("A. 2023:")[0]
    a23 = MODEL.split("A. 2023:")[1].split("B. FITTED")[0]
    b = MODEL.split("B. FITTED ON 2013")[1]
    return a13, a23, b


def auc(block_text, label):
    m = re.search(rf"^\s*{re.escape(label)}\s+([\d.]+)\s", block_text, re.M)
    assert m, label
    return float(m.group(1))


def test_model_auc_claims():
    a13, a23, b = model_blocks()
    rng13 = re.search(r"AUC ([\d.]+) to ([\d.]+), mean", a13).groups()
    rng23 = re.search(r"AUC ([\d.]+) to ([\d.]+), mean", a23).groups()
    s13lo, s13hi = readme_numbers(r"20% of 2013 days held out \(5 random splits\) \| ([\d.]+) to ([\d.]+)")
    s23lo, s23hi = readme_numbers(r"20% of 2023 days held out \(5 random splits\) \| ([\d.]+) to ([\d.]+)")
    assert same(s13lo, float(rng13[0])) and same(s13hi, float(rng13[1]))
    assert same(s23lo, float(rng23[0])) and same(s23hi, float(rng23[1]))
    (cross,) = readme_numbers(r"\*\*2013 model tested on 2023\*\* \| \*\*([\d.]+)\*\*")
    assert same(cross, auc(b, "+ previous leg late?"))
    h, hw, ha, hp, hx = readme_numbers(r"hour alone gives ([\d.]+), adding weekday and month ([\d.]+), airport and airline ([\d.]+), the previous leg ([\d.]+), and weather at departure ([\d.]+)")
    for got, label in [(h, "hour of day"), (hw, "+ weekday, month"), (ha, "+ airport, airline"), (hp, "+ previous leg late?"), (hx, "+ weather at departure")]:
        assert same(got, auc(a13, label)), label
    gb, lg = readme_numbers(r"\(([\d.]+) vs ([\d.]+) in 2013\)")
    assert same(gb, auc(a13, "gradient boosting, same inputs")) and same(lg, auc(a13, "+ previous leg late?"))


def test_model_ageing_and_odds_claims():
    a13, a23, b = model_blocks()
    pred, act = readme_numbers(r"top tenth: ([\d.]+)% predicted vs ([\d.]+)% actual")
    m = re.search(r"decile 10: predicted\s+([\d.]+)%\s+actual\s+([\d.]+)%", b)
    assert same(pred, float(m.group(1))) and same(act, float(m.group(2)))
    (odds,) = readme_numbers(r"multiplies the \*odds\* of being late by about ([\d.]+)")
    assert all(same(odds, float(x)) for x in re.findall(r"odds of being late by ([\d.]+)x", MODEL)) and len(re.findall(r"odds of being late by", MODEL)) == 2
    # "Flights in the riskiest tenth ... about 45 to 53% of the time; the safest tenth about 6 to 12%"
    top = [float(x) for x in re.findall(r"decile 10: predicted\s+[\d.]+%\s+actual\s+([\d.]+)%", MODEL)]
    bottom = [float(x) for x in re.findall(r"decile  1: predicted\s+[\d.]+%\s+actual\s+([\d.]+)%", MODEL)]
    t_lo, t_hi, s_lo, s_hi = readme_numbers(r"about ([\d.]+) to ([\d.]+)% of the time; the safest tenth about ([\d.]+) to ([\d.]+)%")
    assert same(t_lo, min(top)) and same(t_hi, max(top)) and same(s_lo, min(bottom)) and same(s_hi, max(bottom))
    assert "loses about 0.04 AUC on 2023" in README  # derived: 0.690 (2013 held-out days) -> 0.645 (2023)
    assert abs(auc(a13, "+ previous leg late?") - auc(b, "+ previous leg late?") - 0.04) < 0.01


# ---------------------------------------------------------------- Power BI section
def read_csv(name):
    with open(ROOT / "powerbi" / "data" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_power_bi_claims():
    facts = read_csv("delay_facts.csv")
    (rows_claim,) = readme_numbers(r"\(`powerbi/data/delay_facts.csv`, ([\d,]+) rows\)")
    assert num(rows_claim) == len(facts)
    flights = sum(int(r["flights"]) for r in facts)
    delayed = sum(int(r["delayed"]) for r in facts)
    # delay_facts keeps airlines with their flights; the README quotes the unfiltered cards
    k = read_csv("kpis.csv")[0]
    cards_k, cards_total, card_rate = readme_numbers(r"the unfiltered cards show (\d+)K flights \(([\d,]+)\) and a ([\d.]+)% delay rate")
    assert num(cards_total) == float(k["completed_flights"]) and round(float(k["completed_flights"]) / 1000) == num(cards_k)
    assert same(card_rate, 100 * float(k["delay_rate"]))
    assert flights == float(k["completed_flights"]) and abs(delayed / flights * 100 - 100 * float(k["delay_rate"])) < 1e-6
    ewr = {r["origin"]: r for r in read_csv("origin_summary.csv")}["EWR"]
    ek, er = readme_numbers(r"selecting EWR gives (\d+)K flights and ([\d.]+)%")
    assert round(int(ewr["flights"]) / 1000) == num(ek) and same(er, 100 * float(ewr["delay_rate"]))
    casc = {r["previous_leg"]: r for r in read_csv("cascade_by_origin.csv") if r["origin"] == "EWR"}
    late, ok = casc["Previous leg arrived 15+ min late"], casc["Previous leg on time"]
    p_late, p_ok, r_ = readme_numbers(r"with EWR selected they show ([\d.]+)% vs ([\d.]+)% \(([\d.]+)x\)")
    assert same(p_late, 100 * int(late["next_late"]) / int(late["next_legs"]))
    assert same(p_ok, 100 * int(ok["next_late"]) / int(ok["next_legs"]))
    assert same(r_, (int(late["next_late"]) / int(late["next_legs"])) / (int(ok["next_late"]) / int(ok["next_legs"])))
    a, b, c, d = readme_numbers(r"\(([\d,]+) of ([\d,]+) vs ([\d,]+) of ([\d,]+)\)")
    assert (num(a), num(b), num(c), num(d)) == (int(late["next_late"]), int(late["next_legs"]), int(ok["next_late"]), int(ok["next_legs"]))
    # heatmap: "Thursday around 9 pm is the worst cell at 44.3%"
    cell = {}
    for r in facts:
        k_ = (r["iso_weekday"], int(r["hour"]))
        f, d_ = cell.get(k_, (0, 0))
        cell[k_] = (f + int(r["flights"]), d_ + int(r["delayed"]))
    rates = {k_: 100 * d_ / f for k_, (f, d_) in cell.items() if f >= 100}
    worst = max(rates, key=rates.get)
    (wv,) = readme_numbers(r"Thursday around 9 pm is the worst cell at ([\d.]+)%")
    assert worst[0] == "4" and worst[1] in (20, 21) and same(wv, rates[worst]), (worst, rates[worst])


# ---------------------------------------------------------------- top of the README
def compare_row(key):
    for line in COMPARE.split("\n"):
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) == 3 and parts[0] == key:
            return parts[1:]
    raise KeyError(key)


def test_at_a_glance_block():
    top = README.split("## Findings")[0]
    assert "## At a glance" in top
    n13, n23 = readme_numbers(r"in 2013 \(([\d,]+)\) and 2023 \(([\d,]+)\)")
    from fetch_data import EXPECTED_ROWS
    assert num(n13) == EXPECTED_ROWS["nycflights13_flights.csv"] and num(n23) == EXPECTED_ROWS["nycflights23_flights.csv"]

    e13, l13, e23, l23 = readme_numbers(r"before 8 am were delayed ([\d.]+)% of the time against ([\d.]+)% later in the day \(2013\); in 2023 it was ([\d.]+)% against ([\d.]+)%")
    assert same(e13, num(compare_row("late before 8am")[0].rstrip("%"))) and same(l13, num(compare_row("late 8am and after")[0].rstrip("%")))
    assert same(e23, num(compare_row("late before 8am")[1].rstrip("%"))) and same(l23, num(compare_row("late 8am and after")[1].rstrip("%")))

    late, ok, clear_late, clear_ok, late23, ok23 = readme_numbers(
        r"was late ([\d.]+)% of the time against ([\d.]+)% after an on-time one\. It holds with clear weather at both airports \(([\d.]+)% vs ([\d.]+)%\) and in 2023 \(([\d.]+)% vs ([\d.]+)%\)")
    all13 = {r["prev_leg_arrived_late"]: num(r["next_dep_late_pct"]) for r in table(RESULTS, "[14] WITH legs AS")}
    clear13 = {r["prev_leg_arrived_late"]: num(r["next_dep_late_pct"]) for r in table(WEATHER, "[9] SELECT COALESCE") if r["weather_prev_to_next"] == "clear -> clear"}
    assert same(late, all13["True"]) and same(ok, all13["False"])
    assert same(clear_late, clear13["True"]) and same(clear_ok, clear13["False"])
    m = re.match(r"([\d.]+)% \(n=[\d,]+\) vs ([\d.]+)%", compare_row("cascade, all pairs")[1])
    assert same(late23, float(m.group(1))) and same(ok23, float(m.group(2)))

    ex, dl = readme_numbers(r"ExpressJet \(([\d.]+)%\) against Delta \(([\d.]+)%\) is a clear gap")
    a = airlines()
    assert same(ex, num(a["ExpressJet"]["delay_rate_pct"])) and same(dl, num(a["Delta"]["delay_rate_pct"]))
    assert num(a["ExpressJet"]["ci_low_pct"]) > num(a["Delta"]["ci_high_pct"])

    lo, hi, cross = readme_numbers(r"AUC ([\d.]+) to ([\d.]+) on days it never saw, ([\d.]+) when a 2013 model is tested on 2023")
    a13, _a23, b = model_blocks()
    rng = re.search(r"AUC ([\d.]+) to ([\d.]+), mean", a13).groups()
    assert same(lo, float(rng[0])) and same(hi, float(rng[1])) and same(cross, auc(b, "+ previous leg late?"))


def test_calibration_table():
    a13, _a23, b = model_blocks()
    rx = re.compile(r"decile\s+(\d+): predicted\s+([\d.]+)%\s+actual\s+([\d.]+)%")
    same_year, cross_year = rx.findall(a13), rx.findall(b)
    assert len(same_year) == len(cross_year) == 10
    section = README.split("**Does \"40% risk\" mean about 40%?**")[1].split("Build: `python model_delay.py`")[0]
    rows = re.findall(r"^\| (\d+) \| ([\d.]+)% / ([\d.]+)% \| ([\d.]+)% / ([\d.]+)% \|$", section, re.M)
    assert len(rows) == 10, "calibration table must have ten rows"
    for row, (i, pa, aa), (_, pb, ab) in zip(rows, same_year, cross_year):
        assert row == (i, pa, aa, pb, ab), (row, (i, pa, aa, pb, ab))
    gap_same = max(abs(float(p) - float(a)) for _, p, a in same_year)
    gap_cross = max(abs(float(p) - float(a)) for _, p, a in cross_year)
    (g1,) = readme_numbers(r"every group is within ([\d.]+) percentage points")
    (g2,) = readme_numbers(r"the gaps reach ([\d.]+) points")
    assert gap_same <= float(g1) + 1e-9 and abs(gap_cross - float(g2)) < 0.05
    p10, a10, p1, a1, p10x, a10x = readme_numbers(
        r"predicted at ([\d.]+)% and was late ([\d.]+)% of the time\. Across ten years the safest tenth is under-predicted \(([\d.]+)% predicted, ([\d.]+)% actual\) and the riskiest over-predicted \(([\d.]+)% vs ([\d.]+)%\)")
    assert (p10, a10) == same_year[9][1:] and (p1, a1) == cross_year[0][1:] and (p10x, a10x) == cross_year[9][1:]
