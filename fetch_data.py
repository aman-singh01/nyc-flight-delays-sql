"""Download the four public input files into data/ (they are not committed: about 40 MB).

    python fetch_data.py

2013: Rdatasets CSV copies of the nycflights13 R package (flights, weather).
2023: the .rda files of the nycflights23 R package on GitHub, converted to CSV with the same column names.
Both come from US Bureau of Transportation Statistics data. Each file is checked for its expected row count,
so a changed or truncated download stops here with a clear message instead of producing quietly different results.
Needs: pip install pyreadr
"""
import sys
import tempfile
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
RDATASETS = "https://vincentarelbundock.github.io/Rdatasets/csv/nycflights13/{}.csv"
NYC23 = "https://raw.githubusercontent.com/moderndive/nycflights23/main/data/{}.rda"
EXPECTED_ROWS = {  # data rows, header excluded
    "nycflights13_flights.csv": 336_776,
    "nycflights13_weather.csv": 26_115,
    "nycflights23_flights.csv": 435_352,
    "nycflights23_weather.csv": 26_207,
}


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "nyc-flight-delays-sql data fetch"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())


def count_rows(path: Path) -> int:
    with open(path, "rb") as f:
        return sum(1 for _ in f) - 1


def main() -> int:
    import pyreadr

    DATA.mkdir(exist_ok=True)
    for table in ("flights", "weather"):
        out = DATA / f"nycflights13_{table}.csv"
        if not out.exists():
            print(f"downloading {out.name} ...")
            download(RDATASETS.format(table), out)
        out = DATA / f"nycflights23_{table}.csv"
        if not out.exists():
            print(f"downloading and converting {out.name} ...")
            with tempfile.TemporaryDirectory() as tmp:
                rda = Path(tmp) / f"{table}.rda"
                download(NYC23.format(table), rda)
                frame = next(iter(pyreadr.read_r(str(rda)).values()))
                frame.insert(0, "rownames", range(1, len(frame) + 1))  # the Rdatasets CSVs have this column; compare_years.py orders by it
                frame.to_csv(out, index=False)
    bad = 0
    for name, want in EXPECTED_ROWS.items():
        got = count_rows(DATA / name)
        status = "ok" if got == want else f"MISMATCH (expected {want:,})"
        bad += got != want
        print(f"{name}: {got:,} rows {status}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
