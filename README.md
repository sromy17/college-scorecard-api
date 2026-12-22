# College Scorecard Outcomes API — MVP

Clean REST access to the **U.S. Department of Education College Scorecard**
institution dataset: tuition, net price, admissions, completion rates,
student debt and graduate earnings for **6,272 U.S. colleges**.

Why this exists: the official Scorecard API requires every developer to
register for a data.gov API key and speak an awkward dotted-path query
language (`latest.student.size`, `fields=...`). This API serves the same
public-domain data from a self-hosted database with plain filters, labeled
fields, and a derived **earnings-to-debt ratio** on every record.

- **Data source:** U.S. Dept. of Education, College Scorecard,
  *Most Recent Cohorts (Institution-Level)*, release **2026-11-02**.
  U.S. federal government data — **public domain**, commercial use allowed.
  Not affiliated with or endorsed by the Department of Education.
- **Stack:** Python 3.12 · FastAPI · SQLite (2.4 MB, ships in `data/`).
  No upstream calls at request time — responses are local and fast.

## Run it

```bash
cd code
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/build_db.py        # only needed to rebuild data
.venv/bin/uvicorn app.main:app --port 8000
```

To rebuild the database from a newer Scorecard release, download
"Most Recent Cohorts (Institution-Level Data)" from
https://collegescorecard.ed.gov/data into `data/` and re-run
`scripts/build_db.py`. The Department refreshes the data roughly once a
year, so this is an annual 10-minute job.

Interactive docs (auto-generated): `http://localhost:8000/docs`

## Endpoints

### `GET /health`
Service status + institution count. Not billed on RapidAPI.

### `GET /v1/schools/search`
Filter and sort all institutions. All parameters optional.

| Param | Type | Notes |
|---|---|---|
| `q` | string | Name contains (case-insensitive) |
| `state` | string | Two-letter state, e.g. `NC` |
| `city` | string | Exact city match (case-insensitive) |
| `control` | int | `1` Public · `2` Private nonprofit · `3` Private for-profit |
| `predominant_degree` | int | `1` Certificate · `2` Associate · `3` Bachelor's · `4` Graduate |
| `max_tuition_in_state` | int | USD/year ceiling |
| `max_net_price` | int | Average net price ceiling |
| `max_admission_rate` | float | 0.0–1.0 |
| `min_completion_rate` | float | 0.0–1.0 (4-yr rate, falls back to 2-yr) |
| `min_earnings_10yr` | int | Median earnings 10 yrs after entry, USD |
| `operating_only` | bool | Default `true` |
| `sort` | string | `name`, `earnings_desc`, `earnings_asc`, `tuition_asc`, `tuition_desc`, `admission_asc`, `completion_desc`, `debt_asc`, `enrollment_desc` |
| `page`, `per_page` | int | `per_page` max 100 |

Response: `{page, per_page, total, total_pages, results[], source}`.
Each result carries raw fields plus `control_label`,
`predominant_degree_label`, `locale_label`, `average_net_price`, and
`earnings_to_debt_ratio`.

### `GET /v1/schools/{unitid}`
Full record for one institution by IPEDS UNITID. `404` if unknown.

### `GET /v1/states/{state}/stats`
State rollup: institution count, medians (tuition, net price, 10-yr
earnings, graduate debt, completion, admission rate) and the state's
top school by graduate earnings.

## Example calls

```bash
# Bachelor's-granting NC schools whose grads earn $60k+, best first
curl "http://localhost:8000/v1/schools/search?state=NC&predominant_degree=3&min_earnings_10yr=60000&sort=earnings_desc"

# One school (Duke University)
curl "http://localhost:8000/v1/schools/198419"

# North Carolina rollup
curl "http://localhost:8000/v1/states/NC/stats"
```

Example result (abridged, real data):

```json
{
  "name": "Duke University", "city": "Durham", "state": "NC",
  "control_label": "Private nonprofit",
  "admission_rate": 0.0571, "sat_average": 1548,
  "tuition_in_state": 72795, "average_net_price": 23706,
  "completion_rate_4yr": 0.9613, "median_debt_graduates": 13000,
  "median_earnings_10yr": 113937, "earnings_to_debt_ratio": 8.76
}
```

## Notes for production

- Set `SCORECARD_API_KEY` to require an `X-API-Key` header on `/v1/*`
  (for direct sales). Behind RapidAPI, leave it unset — RapidAPI handles
  keys and quotas — and instead set `RAPIDAPI_PROXY_SECRET` to the secret
  from the RapidAPI provider dashboard: the app then rejects any request
  without a matching `X-RapidAPI-Proxy-Secret` header (`/health` exempt,
  so uptime monitors can still reach the origin directly).
- Responses carry `Cache-Control: public, max-age=3600` and an in-process
  LRU cache (512 entries) keyed by query — the dataset changes ~annually,
  so caching is nearly free correctness.
- Missing/suppressed source values are returned as `null`, never `0`.
