# Local MVP acceptance

| SRS checks | Verification |
| --- | --- |
| T01 | Check API documentation, cached quotes, OHLCV history, simulated provider refresh, outage fallback and missing-data responses. |
| T02 | Check known indicator values, insufficient history, deterministic rankings and chronological model validation against a majority baseline. |
| T03 | Add and remove watchlist symbols and portfolios. Check duplicate handling, valuation and persistence across app restarts. |
| T04 | Check above and below crossings, equality, concurrent evaluation and deletion of alerts. |
| T05 | Open the dashboard. Change the history symbol and period, add and remove a watchlist entry and position, then trigger an alert and inspect the report. With no positions or alerts, check the empty messages. Confirm displayed prices are labeled cached. |
| T06 | Install the pinned dependencies in a fresh Python 3.15 environment. Start Uvicorn on loopback and check the dashboard and API docs. Run the suite from the project root. |

Demo order: market history, screener and component scores, watchlist, simulated portfolio, alert evaluation, then the workspace report. The SRS leaves the provider and refresh schedule, score weights, model target and metric, report format, and owner release sign-off open for team approval.


## Verified locally

- All 12 tests passed, including in a fresh Python 3.15 virtual environment installed from the pinned requirements. Dependency checking reported no conflicts.
- A live provider refresh produced usable quote and history data for all 20 configured equities in an isolated cache.
- Headless Edge exercised real dashboard requests, history controls, watchlist and position changes, alert evaluation, reporting, and missing-cache errors.
- Cached quote list, TCS history, screener and report requests took 0.038 to 0.515 seconds on the development machine.

Project-specific remote branch verification, PR review, and owner approval require the team checkout and its owners.
