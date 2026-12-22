#!/usr/bin/env python3
"""Build the slim SQLite database for the College Scorecard Outcomes API.

Reads the U.S. Department of Education College Scorecard
"Most Recent Cohorts - Institution" CSV (public domain data) and extracts
the ~55 fields developers actually query into data/schools.db.

Usage:
    python scripts/build_db.py [path-to-csv] [path-to-db]

Download the CSV (free, no key required):
    https://collegescorecard.ed.gov/data  ->  "Most Recent Cohorts
    (Institution-Level Data)"  (host: ed-public-download.scorecard.network)
"""
import csv
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DEFAULT_CSV = HERE / "data" / "Most-Recent-Cohorts-Institution.csv"
DEFAULT_DB = HERE / "data" / "schools.db"

# Scorecard column -> (our column, type). NULL / PrivacySuppressed -> None.
FIELDS = {
    "UNITID": ("unitid", "int"),
    "OPEID": ("opeid", "str"),
    "INSTNM": ("name", "str"),
    "CITY": ("city", "str"),
    "STABBR": ("state", "str"),
    "ZIP": ("zip", "str"),
    "ACCREDAGENCY": ("accrediting_agency", "str"),
    "INSTURL": ("website", "str"),
    "CONTROL": ("control", "int"),
    "PREDDEG": ("predominant_degree", "int"),
    "HIGHDEG": ("highest_degree", "int"),
    "REGION": ("region", "int"),
    "LOCALE": ("locale", "int"),
    "LATITUDE": ("latitude", "float"),
    "LONGITUDE": ("longitude", "float"),
    "CURROPER": ("currently_operating", "int"),
    "MAIN": ("main_campus", "int"),
    "NUMBRANCH": ("branch_count", "int"),
    "RELAFFIL": ("religious_affiliation", "int"),
    "DISTANCEONLY": ("distance_only", "int"),
    "ADM_RATE": ("admission_rate", "float"),
    "SAT_AVG": ("sat_average", "int"),
    "ACTCM25": ("act_25th", "int"),
    "ACTCM75": ("act_75th", "int"),
    "APPL_SCH_N": ("applicants", "int"),
    "UGDS": ("undergrad_enrollment", "int"),
    "UGDS_WHITE": ("pct_white", "float"),
    "UGDS_BLACK": ("pct_black", "float"),
    "UGDS_HISP": ("pct_hispanic", "float"),
    "UGDS_ASIAN": ("pct_asian", "float"),
    "PPTUG_EF": ("pct_part_time", "float"),
    "FIRST_GEN": ("pct_first_generation", "float"),
    "PCTFLOAN": ("pct_federal_loan", "float"),
    "INC_PCT_LO": ("pct_low_income", "float"),
    "MD_FAMINC": ("median_family_income", "int"),
    "NPT4_PUB": ("net_price_public", "int"),
    "NPT4_PRIV": ("net_price_private", "int"),
    "COSTT4_A": ("cost_of_attendance", "int"),
    "TUITIONFEE_IN": ("tuition_in_state", "int"),
    "TUITIONFEE_OUT": ("tuition_out_of_state", "int"),
    "ROOMBOARD_ON": ("room_and_board", "int"),
    "BOOKSUPPLY": ("books_and_supplies", "int"),
    "AVGFACSAL": ("avg_faculty_salary", "int"),
    "PFTFAC": ("pct_fulltime_faculty", "float"),
    "C150_4": ("completion_rate_4yr", "float"),
    "C150_L4": ("completion_rate_2yr", "float"),
    "RET_FT4": ("retention_rate_4yr", "float"),
    "RET_FTL4": ("retention_rate_2yr", "float"),
    "DEBT_MDN": ("median_debt_all", "int"),
    "GRAD_DEBT_MDN": ("median_debt_graduates", "int"),
    "GRAD_DEBT_N": ("debt_sample_size", "int"),
    "RPY_3YR_RT": ("repayment_rate_3yr", "float"),
    "CDR3": ("loan_default_rate_3yr", "float"),
    "MD_EARN_WNE_P6": ("median_earnings_6yr", "int"),
    "MD_EARN_WNE_P10": ("median_earnings_10yr", "int"),
    "COUNT_ED": ("earnings_sample_size", "int"),
}

MISSING = {"", "NULL", "PrivacySuppressed", "PS"}


def convert(raw, kind):
    if raw is None or raw.strip() in MISSING:
        return None
    raw = raw.strip()
    try:
        if kind == "int":
            return int(float(raw))
        if kind == "float":
            return float(raw)
    except ValueError:
        return None
    return raw


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV
    db_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_DB
    if not csv_path.exists():
        sys.exit(f"CSV not found: {csv_path}\nDownload it from https://collegescorecard.ed.gov/data")

    cols = ", ".join(f"{name} {'INTEGER' if t == 'int' else 'REAL' if t == 'float' else 'TEXT'}"
                     for name, t in ((v[0], v[1]) for v in FIELDS.values()))
    col_names = [v[0] for v in FIELDS.values()]

    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    con.execute(f"CREATE TABLE schools ({cols})")
    con.execute("CREATE UNIQUE INDEX idx_schools_unitid ON schools(unitid)")
    con.execute("CREATE INDEX idx_schools_state ON schools(state)")
    con.execute("CREATE INDEX idx_schools_name ON schools(name)")

    placeholders = ", ".join("?" * len(col_names))
    rows = 0
    with csv_path.open(newline="", encoding="utf-8", errors="replace") as fh:
        reader = csv.DictReader(fh)
        batch = []
        for record in reader:
            batch.append(tuple(convert(record.get(src), kind)
                               for src, (_, kind) in FIELDS.items()))
            if len(batch) >= 1000:
                con.executemany(f"INSERT INTO schools VALUES ({placeholders})", batch)
                rows += len(batch)
                batch.clear()
        if batch:
            con.executemany(f"INSERT INTO schools VALUES ({placeholders})", batch)
            rows += len(batch)
    con.commit()
    total = con.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    with_earn = con.execute(
        "SELECT COUNT(*) FROM schools WHERE median_earnings_10yr IS NOT NULL").fetchone()[0]
    con.close()
    print(f"Inserted {rows} rows; schools table has {total} institutions, "
          f"{with_earn} with 10-yr median earnings. DB: {db_path}")


if __name__ == "__main__":
    main()
