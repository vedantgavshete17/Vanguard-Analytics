# Vanguard Analytics

Vanguard Analytics is a local, single-user workspace for 20 NSE equities. It uses INR, cached daily data, and simulated positions.

## Run on Windows

Use Python 3.15 from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open the [dashboard](http://127.0.0.1:8000) or [OpenAPI docs](http://127.0.0.1:8000/docs). The dashboard and API share an origin. Optional environment settings are documented in `.env.example`. SQLite creates its tables at startup.

## Market data

The included CSV cache can serve the dashboard offline. The quote API uses unadjusted daily closes after a refresh. The bundled legacy cache has adjusted closes, and the API labels that source explicitly. History always uses corporate-action-adjusted OHLC. Cached quotes include their NSE session date. Daily dates represent exchange sessions in Asia/Kolkata. Refresh runs on demand, excludes the current session, and retains an existing CSV when the provider fails or supplies insufficient data. The API returns 503 when requested market data is unavailable and 404 for an unknown stock. The universe remains available for editing local records during cache failures.

```powershell
.\.venv\Scripts\python.exe -m market_data
.\.venv\Scripts\python.exe -m market_data RELIANCE TCS
```

History supports `1mo`, `3mo`, `6mo`, `1y`, `2y` and `max`, relative to the latest cached session. Rows use the last valid record for a duplicated date. The screener requires 50 sessions and excludes rows with unavailable score inputs. Scores use trend (25), RSI (25), MACD (20), volume (15), and stability (15). Equal scores sort by symbol. Indicator windows follow the existing engine: SMA 20/50, EMA 12/26, RSI 14, MACD 12/26/9, and volume ratio and volatility over 20 sessions.

## Portfolio, alerts and reports

Position cost and quantity must be positive. Market value is quantity times the cached close. Unrealized P/L is market value minus cost basis. Reports identify how many positions contributed to valuation totals.

Evaluate alerts from the dashboard or with `POST /api/alerts/evaluate`. A first matching observation or subsequent crossing produces one event. Matching includes equality. Repeated evaluation of the same or older session leaves the evaluation state unchanged. Alerts evaluate the latest available cached close and may miss crossings between evaluations.

Model validation is available per symbol. See [the model report](docs/model_report.md) for the target, split and comparison.

## Test

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider tests
```

The tests use temporary databases and mocked provider responses. The [release checklist](docs/mvp_acceptance.md) describes the local demo checks and team approval items.
