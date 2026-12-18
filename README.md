# Vanguard Analytics conference demo

This package runs the integrated FastAPI backend, market history, model and browser dashboard. The 20 NSE tickers use reproducible synthetic prices. Paper trades use simulated prices and the stop-loss timer uses an in-process demo broker. The demo does not call Kite or Yahoo, submit orders, or require the original workspace. The workspace quote bar and Market quote board show bounded synthetic ticks updated every three seconds. Regular alerts and simulated Kite stop-loss rules are evaluated by the server even when the Alerts page is closed. Charts, rankings, and paper fills still use the synthetic daily history.

## Run locally on Windows

From this folder in PowerShell with Python 3.13 installed:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe demo_app.py
```

Open http://127.0.0.1:8010/login. The terminal prints a temporary password for username reviewer. Keep that terminal open. Visitors can also create an account with email and password. Each account gets its own simulation workspace. Demo state is temporary unless VANGUARD_DEMO_STATE_DIR points to persistent storage. The local demo defaults to temporary state. Hosted deployments require PostgreSQL.

## Reviewer walkthrough

1. Open Market, select TCS and expand Model outlook and validation.
2. Open Technical Screener and filter the ranked symbols.
3. Open Portfolio and record a simulated buy and sell at the cached price.
4. Open Alerts, choose TCS, and watch the simulated price change around INR 100. Add an At or above alert with threshold 99. Its event appears automatically. Check alerts now is also available for an immediate evaluation. Expand Zerodha Kite stop-loss alerts and enter reviewer-demo as the control token.
5. Arm a TCS intraday rule. Choose Long, At or above, alert price 99, five seconds, one share, stop trigger 95, and limit 94.
6. Watch the countdown finish in the Simulated state. No order goes to a trading platform.

## Host on Render


Set VANGUARD_DEMO_PASSWORD and DATABASE_URL in the Render service environment. Use a dedicated empty PostgreSQL database with a direct connection URL and a role that can create schemas. External connections require a trusted TLS certificate. The app creates vanguard_demo and vanguard_demo_member_<id> schemas at startup or first use. Never put the URL in Git. Hosted startup fails if the URL is missing or the database is unreachable.

Existing temporary SQLite data is not imported. Set up the database before redeploying. Accounts and paper portfolios created on PostgreSQL persist across app restarts. A session lasts eight hours, or 30 days if you choose to stay signed in on a private device. Sign out to revoke the current session. Changing your password or MFA revokes other sessions. Incomplete MFA challenges end on restart. Data retention and backups depend on the database provider.
