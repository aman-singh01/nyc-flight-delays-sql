"""Rebuild the committed result files from the raw data and require them to match exactly.

Needs the four input files in data/ (run `python fetch_data.py` first); skipped when they are missing.
Together with test_readme_numbers.py this closes the chain: raw data -> SQL -> results files -> README.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"
NEEDED = ["nycflights13_flights.csv", "nycflights13_weather.csv", "nycflights23_flights.csv", "nycflights23_weather.csv"]
pytestmark = pytest.mark.skipif(not all((D / n).exists() for n in NEEDED), reason="run `python fetch_data.py` first")


def run(*args):
    out = subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, capture_output=True, text=True, check=True)
    return out.stdout.replace("\r\n", "\n")


def committed(name):
    return (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_sql_results_reproduce():
    assert run("run_analysis.py", "data/nycflights13_flights.csv", "sql/02_nycflights13_analysis.sql") == committed("results.txt")


def test_weather_check_reproduces():
    got = run("run_analysis.py", "data/nycflights13_flights.csv", "sql/03_cascade_weather_check.sql", "data/nycflights13_weather.csv")
    assert got == committed("results_weather.txt")


def test_year_comparison_reproduces():
    got = run("compare_years.py", *(f"data/{n}" for n in NEEDED))
    assert got == committed("results_compare_years.txt")
