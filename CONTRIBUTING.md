# Contributing to nyc-flight-delays-sql

Corrections to the analysis are the most useful contribution: a number that does not hold up, a query that is wrong, or a claim the data does not support. I review when I can and do not promise a timeline.

## Set up

```bash
git clone https://github.com/aman-singh01/nyc-flight-delays-sql.git
cd nyc-flight-delays-sql
pip install -r requirements.txt
```

## Before you open a pull request

```bash
python -m pytest tests/test_readme_numbers.py -q
```

This test needs no data download. It compares the numbers written in the README with the result files in the repository, so a number cannot drift from its source. If you change an analysis, regenerate the matching `results*.txt` file and update the README so the test passes. CI also rebuilds the dataset and the dashboard, and runs an accessibility check on the dashboard (see `.github/workflows/ci.yml`).

## What a good change looks like

- Say which data the change uses (2013 or 2023) and how you checked it.
- Keep claims as strong as the data allows. The README already says what the model cannot do, so do not remove those limits.
- Do not commit the large raw data files.

## Reporting a problem

Open an issue with the query or number, what you got, and what you expected.
