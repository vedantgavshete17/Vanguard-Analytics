# Vanguard Analytics

Vanguard Analytics is a local workspace for 20 NSE equities. It uses INR, cached daily data, and simulated positions.

## Run on Windows

Set VANGUARD_LOGIN_USERNAME and VANGUARD_LOGIN_PASSWORD in the local .env file before starting the server. Open the app from the same origin as the API and sign in. Sign-ins persist across restarts of the same database for eight hours, or 30 days when requested on a private device. Sign out to revoke a session. Use one Uvicorn worker for this local workspace.

Use Python 3.15 from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open the [dashboard](http://127.0.0.1:8000) or [OpenAPI docs](http://127.0.0.1:8000/docs). The dashboard and API share an origin. Optional environment settings are documented in `.env.example`. SQLite creates its tables at startup.

## Sign-in settings

New users can create an account with an email and password. Each account has its own paper portfolio, watchlist, trade history, alerts and browser preferences. The original owner account keeps its existing data and remains the only account with access to live Kite controls. Email is used as the sign-in identifier and is not verified by a mail service.

Sign in with the setup credentials and open Profile → Sign-in settings. Save an email from any provider and a password of at least 12 characters. The app stores a salted password hash. The email serves as the local username and the app does not send email. The original setup credentials stop working after an email and password are saved.

The owner can enable an authenticator app in Sign-in settings. Add the displayed key as a time-based account and confirm a code. After activation, both email and Google sign-in require an unused code. Keep access to your authenticator. This local implementation does not provide email-based resets or recovery codes.

To enable Google for this private workspace, create a Google Cloud OAuth web client and register the exact callback URL used by the application. For the local dashboard, use http://127.0.0.1:8001/login/google/callback. Set the four VANGUARD_GOOGLE variables in .env and restart. Google sign-in is restricted to the configured owner account and initially links a verified Gmail or Google Workspace account.

## Market data

The included CSV cache can serve the dashboard offline. The quote API uses unadjusted daily closes after a refresh. The bundled legacy cache has adjusted closes, and the API labels that source explicitly. History always uses corporate-action-adjusted OHLC. Cached quotes include their NSE session date. Daily dates represent exchange sessions in Asia/Kolkata. Refresh runs on demand, excludes the current session, and retains an existing CSV when the provider fails or supplies insufficient data. The API returns 503 when requested market data is unavailable and 404 for an unknown stock. The universe remains available for editing local records during cache failures.

```powershell
.\.venv\Scripts\python.exe -m market_data
.\.venv\Scripts\python.exe -m market_data RELIANCE TCS
```

History supports `1mo`, `3mo`, `6mo`, `1y`, `2y` and `max`, relative to the latest cached session. Rows use the last valid record for a duplicated date. The screener requires 50 sessions and excludes rows with unavailable score inputs. Scores use trend (25), RSI (25), MACD (20), volume (15), and stability (15). Equal scores sort by symbol. Indicator windows follow the existing engine: SMA 20/50, EMA 12/26, RSI 14, MACD 12/26/9, and volume ratio and volatility over 20 sessions.

## Portfolio, alerts and reports

The simulated portfolio supports buying and selling at the latest cached close. Simulated sells use oldest holdings first, and trade history records the cache date and realized P/L. Trades in this panel only update the local simulation. Use the Zerodha Kite link for manual live order entry.

Position cost and quantity must be positive. Market value is quantity times the cached close. Unrealized P/L is market value minus cost basis. Reports identify how many positions contributed to valuation totals.

Evaluate alerts from the dashboard or with `POST /api/alerts/evaluate`. A first matching observation or subsequent crossing produces one event. Matching includes equality. Repeated evaluation of the same or older session leaves the evaluation state unchanged. Alerts evaluate the latest available cached close and may miss crossings between evaluations.

Model validation is available per symbol. See [the model report](docs/model_report.md) for the target, split and comparison.

## Zerodha Kite stop-loss alerts

Configure the Kite API key, current access token and expected Kite user ID in the local .env. Set VANGUARD_KITE_CONTROL_TOKEN to a separate random secret. Keep the app bound to localhost. The worker checks Kite while the app is running. Open Zerodha Kite stop-loss alerts in the dashboard and enter the control token. For API access, use the Authorize button in the local OpenAPI docs and enter the control token to create, list or cancel rules under /api/kite/stop-loss.

Each one-shot rule takes an NSE symbol, threshold and direction, countdown seconds, side, quantity, stop trigger and limit price. Set product to MIS for an intraday stop-limit order or CNC for a delivery sell GTT. CNC requires enough authorized, settled NSE shares. Day orders expire at the end of the trading day. A triggered stop-limit or GTT limit order may remain unfilled.

The list response reports the deadline and server time in Unix seconds. At expiry the app checks the broker position and outstanding exit orders, then submits only with a recent Kite trade and a stop that has not already been crossed. Rules that miss their deadline by more than 30 seconds are skipped. A submission with an uncertain outcome requires checking Kite. A submitted status means Kite returned an order or trigger ID. Check Kite for its subsequent status and any delivery authorization requirements.

VANGUARD_KITE_LIVE defaults to false. Simulation reads Kite data and exercises the countdown without placing orders. Live mode processes only rules newly created in live mode for the configured account. Resolve a simulated countdown before creating a live rule for the same instrument.

## Test

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider tests
```

The tests use temporary databases and mocked provider responses. The [release checklist](docs/mvp_acceptance.md) describes the local demo checks and team approval items.

## Automatic alert reliability

Alerts shows the last background check, missing quotes or broker failures, and recorded gaps between checks. These records persist in the workspace database. A gap is detected on the next check. A gap does not imply that prices were observed during that time.

For an independently supervised **read-only price-alert process**, set VANGUARD_POSITION_ALERT_WORKER=external for both processes and run the worker alongside the web service:

    python -m backend.position_alert_worker

Both processes must use the same persistent workspace database and workspace directory. Run one alert worker. The command does not submit orders. The owner?s separate Kite stop-loss order workflow still runs in the web process.

## Optional PostgreSQL storage

Set DATABASE_URL in the server environment to use a dedicated PostgreSQL database instead of local SQLite. Use a direct connection URL with schema creation privileges and a trusted server certificate. External connections enforce full TLS verification. Keep the URL out of version control. The server creates a vanguard schema for authentication and one schema per registered workspace. Switching databases does not import existing SQLite data.

Run the tests with VANGUARD_TEST_POSTGRES set to a disposable PostgreSQL database to exercise server restart and member isolation. The tests create isolated schemas there.
