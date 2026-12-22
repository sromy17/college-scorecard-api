"""College Scorecard Outcomes API — MVP.

Clean, developer-friendly REST access to the U.S. Department of Education
College Scorecard institution dataset (public domain): tuition, net price,
admissions, completion, student debt and graduate earnings for ~6,300
U.S. colleges — without the official API's data.gov key requirement or
its dotted-path query language.

Run locally:
    python scripts/build_db.py            # one-time data build
    uvicorn app.main:app --port 8000

Optional: set SCORECARD_API_KEY to require an X-API-Key header
(used for direct sales). Set RAPIDAPI_PROXY_SECRET to the secret from
the RapidAPI provider dashboard to accept only traffic proxied through
RapidAPI (X-RapidAPI-Proxy-Secret header); /health stays exempt so
uptime monitors can hit the origin directly. Both unset = local dev.
See launch-checklist.md.
"""
import hmac
import os
import sqlite3
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

DB_PATH = Path(os.environ.get(
    "SCORECARD_DB",
    Path(__file__).resolve().parent.parent / "data" / "schools.db"))
API_KEY = os.environ.get("SCORECARD_API_KEY")  # optional direct-sale gate
PROXY_SECRET = os.environ.get("RAPIDAPI_PROXY_SECRET")  # RapidAPI-only gate
DATA_SOURCE = ("U.S. Department of Education, College Scorecard "
               "(Most Recent Cohorts, Institution-Level, release 2026-11-02). "
               "Public domain; not affiliated with or endorsed by the U.S. "
               "Department of Education.")

CONTROL_LABELS = {1: "Public", 2: "Private nonprofit", 3: "Private for-profit"}
DEGREE_LABELS = {0: "Not classified", 1: "Certificate", 2: "Associate",
                 3: "Bachelor's", 4: "Graduate"}
LOCALE_LABELS = {
    11: "City: Large", 12: "City: Midsize", 13: "City: Small",
    21: "Suburb: Large", 22: "Suburb: Midsize", 23: "Suburb: Small",
    31: "Town: Fringe", 32: "Town: Distant", 33: "Town: Remote",
    41: "Rural: Fringe", 42: "Rural: Distant", 43: "Rural: Remote",
}
SORTS = {
    "name": "name ASC",
    "earnings_desc": "median_earnings_10yr DESC NULLS LAST",
    "earnings_asc": "median_earnings_10yr ASC NULLS LAST",
    "tuition_asc": "tuition_in_state ASC NULLS LAST",
    "tuition_desc": "tuition_in_state DESC NULLS LAST",
    "admission_asc": "admission_rate ASC NULLS LAST",
    "completion_desc": "completion_rate_4yr DESC NULLS LAST",
    "debt_asc": "median_debt_graduates ASC NULLS LAST",
    "enrollment_desc": "undergrad_enrollment DESC NULLS LAST",
}

app = FastAPI(
    title="College Scorecard Outcomes API",
    version="0.1.0",
    description="Tuition, net price, completion, debt and graduate earnings "
                "for ~6,300 U.S. colleges. Source: U.S. Dept. of Education "
                "College Scorecard (public domain).",
)


def get_db() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


@app.middleware("http")
async def rapidapi_proxy_gate(request: Request, call_next):
    """Behind RapidAPI, only marketplace-proxied traffic should reach the
    origin. RapidAPI attaches an X-RapidAPI-Proxy-Secret header to every
    forwarded request; when RAPIDAPI_PROXY_SECRET is set, reject anything
    without a matching header. /health is exempt (uptime monitors and host
    health checks hit the origin directly). Env var unset = local dev,
    no check. Constant-time comparison so the secret can't be timed."""
    if PROXY_SECRET and request.url.path != "/health":
        provided = request.headers.get("x-rapidapi-proxy-secret")
        if not provided or not hmac.compare_digest(provided, PROXY_SECRET):
            return JSONResponse(
                {"detail": "Forbidden: this API is only accessible through RapidAPI."},
                status_code=403)
    return await call_next(request)


@app.middleware("http")
async def gate_and_headers(request: Request, call_next):
    if API_KEY and request.url.path.startswith("/v1/"):
        if request.headers.get("x-api-key") != API_KEY:
            return JSONResponse({"detail": "Invalid or missing X-API-Key header."},
                                status_code=401)
    response = await call_next(request)
    response.headers["X-Data-Source"] = "US Dept of Education College Scorecard (public domain)"
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


def enrich(row: dict) -> dict:
    """Add human labels and a derived earnings-to-debt ratio."""
    row["control_label"] = CONTROL_LABELS.get(row.get("control"))
    row["predominant_degree_label"] = DEGREE_LABELS.get(row.get("predominant_degree"))
    row["highest_degree_label"] = DEGREE_LABELS.get(row.get("highest_degree"))
    row["locale_label"] = LOCALE_LABELS.get(row.get("locale"))
    earn, debt = row.get("median_earnings_10yr"), row.get("median_debt_graduates")
    row["earnings_to_debt_ratio"] = (
        round(earn / debt, 2) if earn and debt else None)
    # Single net-price field: public institutions publish NPT4_PUB, privates NPT4_PRIV.
    row["average_net_price"] = (
        row.get("net_price_public") if row.get("net_price_public") is not None
        else row.get("net_price_private"))
    return row


@lru_cache(maxsize=512)
def _search_cached(cache_key: str, sql_where: str, params: tuple,
                    order: str, limit: int, offset: int) -> tuple[int, tuple]:
    con = get_db()
    total = con.execute(f"SELECT COUNT(*) FROM schools WHERE {sql_where}",
                        params).fetchone()[0]
    rows = con.execute(
        f"SELECT * FROM schools WHERE {sql_where} ORDER BY {order} LIMIT ? OFFSET ?",
        (*params, limit, offset)).fetchall()
    con.close()
    return total, tuple(dict(r) for r in rows)


@app.get("/health")
def health():
    con = get_db()
    n = con.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    con.close()
    return {"status": "ok", "institutions": n, "data_source": DATA_SOURCE}


@app.get("/v1/schools/search")
def search_schools(
    q: Optional[str] = Query(None, max_length=120,
                             description="Name contains (case-insensitive)"),
    state: Optional[str] = Query(None, min_length=2, max_length=2,
                                 description="Two-letter state, e.g. NC"),
    city: Optional[str] = Query(None, max_length=60),
    control: Optional[int] = Query(None, ge=1, le=3,
                                   description="1=Public, 2=Private nonprofit, 3=Private for-profit"),
    predominant_degree: Optional[int] = Query(None, ge=1, le=4,
                                              description="1=Certificate, 2=Associate, 3=Bachelor's, 4=Graduate"),
    max_tuition_in_state: Optional[int] = Query(None, ge=0, le=200000),
    max_net_price: Optional[int] = Query(None, ge=0, le=200000),
    max_admission_rate: Optional[float] = Query(None, ge=0.0, le=1.0),
    min_completion_rate: Optional[float] = Query(None, ge=0.0, le=1.0),
    min_earnings_10yr: Optional[int] = Query(None, ge=0, le=500000),
    operating_only: bool = Query(True),
    sort: str = Query("name"),
    page: int = Query(1, ge=1, le=1000),
    per_page: int = Query(20, ge=1, le=100),
):
    if sort not in SORTS:
        raise HTTPException(422, f"sort must be one of: {', '.join(sorted(SORTS))}")
    where, params = ["1=1"], []
    if operating_only:
        where.append("currently_operating = 1")
    if q:
        where.append("LOWER(name) LIKE ?")
        params.append(f"%{q.lower()}%")
    if state:
        where.append("state = ?")
        params.append(state.upper())
    if city:
        where.append("LOWER(city) = ?")
        params.append(city.lower())
    if control is not None:
        where.append("control = ?")
        params.append(control)
    if predominant_degree is not None:
        where.append("predominant_degree = ?")
        params.append(predominant_degree)
    if max_tuition_in_state is not None:
        where.append("tuition_in_state <= ?")
        params.append(max_tuition_in_state)
    if max_net_price is not None:
        where.append("COALESCE(net_price_public, net_price_private) <= ?")
        params.append(max_net_price)
    if max_admission_rate is not None:
        where.append("admission_rate <= ?")
        params.append(max_admission_rate)
    if min_completion_rate is not None:
        where.append("COALESCE(completion_rate_4yr, completion_rate_2yr) >= ?")
        params.append(min_completion_rate)
    if min_earnings_10yr is not None:
        where.append("median_earnings_10yr >= ?")
        params.append(min_earnings_10yr)

    sql_where = " AND ".join(where)
    cache_key = f"{sql_where}|{params}|{sort}|{page}|{per_page}|{time.time() // 3600}"
    total, rows = _search_cached(cache_key, sql_where, tuple(params),
                                 SORTS[sort], per_page, (page - 1) * per_page)
    return {
        "page": page, "per_page": per_page, "total": total,
        "total_pages": (total + per_page - 1) // per_page,
        "results": [enrich(dict(r)) for r in rows],
        "source": DATA_SOURCE,
    }


@app.get("/v1/schools/{unitid}")
def get_school(unitid: int):
    con = get_db()
    row = con.execute("SELECT * FROM schools WHERE unitid = ?", (unitid,)).fetchone()
    con.close()
    if row is None:
        raise HTTPException(404, f"No institution with UNITID {unitid}.")
    return {"school": enrich(dict(row)), "source": DATA_SOURCE}


def _median(con, column: str, where: str, params: tuple):
    values = [r[0] for r in con.execute(
        f"SELECT {column} FROM schools WHERE {where} AND {column} IS NOT NULL "
        f"ORDER BY {column}", params)]
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else round((values[mid - 1] + values[mid]) / 2, 4)


@app.get("/v1/states/{state}/stats")
def state_stats(state: str):
    state = state.upper()
    if len(state) != 2:
        raise HTTPException(422, "state must be a two-letter code, e.g. NC.")
    con = get_db()
    where, params = "state = ? AND currently_operating = 1", (state,)
    count = con.execute(f"SELECT COUNT(*) FROM schools WHERE {where}", params).fetchone()[0]
    if count == 0:
        con.close()
        raise HTTPException(404, f"No operating institutions found for state {state}.")
    stats = {
        "state": state,
        "institution_count": count,
        "median_tuition_in_state": _median(con, "tuition_in_state", where, params),
        "median_net_price": _median(con, "COALESCE(net_price_public, net_price_private)",
                                    where, params),
        "median_earnings_10yr": _median(con, "median_earnings_10yr", where, params),
        "median_debt_graduates": _median(con, "median_debt_graduates", where, params),
        "median_completion_rate_4yr": _median(con, "completion_rate_4yr", where, params),
        "median_admission_rate": _median(con, "admission_rate", where, params),
    }
    top = con.execute(
        f"SELECT * FROM schools WHERE {where} AND median_earnings_10yr IS NOT NULL "
        "ORDER BY median_earnings_10yr DESC LIMIT 1", params).fetchone()
    con.close()
    stats["top_school_by_earnings"] = enrich(dict(top)) if top else None
    return {"stats": stats, "source": DATA_SOURCE}
