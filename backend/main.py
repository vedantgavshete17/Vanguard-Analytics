"""Local JSON API and same-origin dashboard."""

import asyncio
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, insert, select, update

from backend.database import (
    ROOT, alert_events, alerts, default_engine, initialize, lock_workspace, positions, upsert, watchlist,
)
from backend.kite_stop_loss import kite_router, kite_settings, run_worker
from backend.login import install_login
from backend.owner_credentials import credentials
from backend.paper_trading import trade_router
from backend.position_alerts import position_alert_router, run_position_alerts
from backend.schemas import (
    AlertInput, HistoryResponse, PositionInput, Quote, ScreenerRow, SymbolInput,
)
from backend.workspaces import Workspaces
from market_data import STOCKS, get_all_quotes, get_history, get_stock_quote
from ml_engine.prediction import evaluate_direction
from ml_engine.ranking import rank_stocks

Period = Literal["1mo", "3mo", "6mo", "1y", "2y", "max"]


def now():
    return datetime.now(timezone.utc).isoformat()


def supported_symbol(value):
    symbol = value.strip().upper()
    if symbol not in STOCKS:
        raise HTTPException(404, "Unknown NSE symbol")
    return symbol


def quote_or_none(symbol):
    try:
        return get_stock_quote(symbol)
    except FileNotFoundError:
        return None


def portfolio_rows(connection):
    result = []
    quotes = {}
    for row in connection.execute(select(positions).order_by(positions.c.id)).mappings():
        symbol = row["symbol"]
        if symbol not in quotes:
            quotes[symbol] = quote_or_none(symbol)
        quote = quotes[symbol]
        quantity = Decimal(str(row["quantity"]))
        cost = quantity * Decimal(str(row["average_cost"]))
        market_value = quantity * Decimal(str(quote["price"])) if quote else None
        result.append({
            **row, "quote": quote, "currency": "INR", "cost_basis": float(cost),
            "market_value": float(market_value) if quote else None,
            "unrealized_pl": float(market_value - cost) if quote else None,
        })
    return result


def evaluate_alerts(engine, quote_source=quote_or_none):
    with engine.begin() as connection:
        lock_workspace(connection)
        active_alerts = connection.execute(select(alerts).where(alerts.c.active)).mappings().all()
        quotes = {}
        for alert in active_alerts:
            symbol = alert["symbol"]
            if symbol not in quotes:
                quotes[symbol] = quote_source(symbol)
            quote = quotes[symbol]
            if quote is None or (alert["last_as_of"] and quote["as_of"] <= alert["last_as_of"]):
                continue
            price = quote["price"]
            matched = price >= alert["threshold"] if alert["direction"] == "above" else price <= alert["threshold"]
            if matched and not alert["last_matched"]:
                connection.execute(insert(alert_events).values(
                    alert_id=alert["id"], triggered_at=now(),
                    observed_as_of=quote["as_of"], observed_price=price,
                ))
            connection.execute(update(alerts).where(alerts.c.id == alert["id"]).values(
                last_as_of=quote["as_of"], last_matched=matched,
            ))


def screener_results():
    rows = rank_stocks()
    if not rows:
        raise HTTPException(503, "No eligible stock history in cache")
    return [{
        **row, "as_of": row["analysis_date"], "components": row["score_breakdown"],
        "status": "ok", "is_stale": True,
    } for row in rows]


def create_app(engine=None, *, alert_quote=quote_or_none, auth_engine=None, demo=False):
    engine = default_engine() if engine is None else engine
    auth_database = engine if auth_engine is None else auth_engine
    workspaces = Workspaces(engine)

    kite, kite_access, kite_live = kite_settings()

    @asynccontextmanager
    async def lifespan(_app):
        initialize(engine)
        if auth_engine is not None:
            initialize(auth_database)
        stop = asyncio.Event()
        worker = asyncio.create_task(run_worker(engine, kite, kite_live, stop)) if kite and not demo else None
        monitoring = asyncio.create_task(run_position_alerts(workspaces, alert_quote, None if demo else kite, stop))
        try:
            yield
        finally:
            stop.set()
            await monitoring
            if worker:
                await worker
                kite.client.close()
            workspaces.dispose()

    app = FastAPI(title="Vanguard Analytics", version="0.1.0", lifespan=lifespan)
    app.state.workspaces = workspaces
    app.include_router(kite_router(
        engine, kite_access, kite.account if kite else None, kite_live,
        workspace_for=workspaces.for_request, allow_members=demo and not kite_live,
    ))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, error):
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]})

    origin = os.getenv("VANGUARD_FRONTEND_ORIGIN")
    if origin:
        app.add_middleware(
            CORSMiddleware, allow_origins=[origin],
            allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"],
        )

    app.include_router(trade_router(engine, workspace_for=workspaces.for_request, alert_quote=alert_quote))
    app.include_router(position_alert_router(workspaces.for_request, bool(kite) and not demo, alert_quote))
    install_login(app, auth_database, demo=demo, linked_owner=auth_engine is not None)
    from backend import rag
    rag.install(app, workspaces, portfolio_rows)

    from market_data.overview import Overview
    overview = Overview()

    @app.get("/api/market-overview")
    def market_overview(refresh: bool = False):
        return overview.read(refresh)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/universe")
    def universe():
        return STOCKS

    @app.get("/api/stocks", response_model=list[Quote])
    def stocks():
        quotes = get_all_quotes()
        if all(quote["price"] is None for quote in quotes):
            raise HTTPException(503, "No stock quotes in cache")
        return quotes

    @app.get("/api/stocks/{symbol}", response_model=Quote)
    def stock(symbol: str):
        quote = quote_or_none(supported_symbol(symbol))
        if quote is None:
            raise HTTPException(503, "Stock quote unavailable")
        return quote

    @app.get("/api/stocks/{symbol}/history", response_model=HistoryResponse)
    def history(symbol: str, period: Period = "max"):
        symbol = supported_symbol(symbol)
        try:
            rows = get_history(symbol, period)
        except FileNotFoundError as error:
            raise HTTPException(503, "Historical data unavailable") from error
        rows["date"] = rows["date"].dt.strftime("%Y-%m-%d")
        return {
            "symbol": symbol, "currency": "INR", "source": "synthetic_history_cache",
            "as_of": rows["date"].iloc[-1], "is_stale": True,
            "records": [{"symbol": symbol, **row} for row in rows.to_dict("records")],
        }

    @app.get("/api/stocks/{symbol}/model")
    def model(symbol: str):
        symbol = supported_symbol(symbol)
        try:
            rows = get_history(symbol)
        except FileNotFoundError:
            return {"symbol": symbol, "status": "unavailable", "reason": "Cached history is unavailable."}
        from ml_engine.scenario import scenarios
        try:
            scenario = scenarios().get(symbol)
        except (OSError, ValueError, IndexError):
            scenario = None
        return {"symbol": symbol, "preopen_scenario": scenario, **evaluate_direction(rows)}

    @app.get("/api/screener", response_model=list[ScreenerRow])
    def screener():
        return screener_results()

    @app.get("/api/watchlist")
    def list_watchlist(request: Request):
        with workspaces.for_request(request).connect() as connection:
            return [dict(row) for row in connection.execute(select(watchlist).order_by(watchlist.c.symbol)).mappings()]

    @app.post("/api/watchlist", status_code=201)
    def add_watchlist(body: SymbolInput, request: Request):
        with workspaces.for_request(request).begin() as connection:
            result = connection.execute(upsert(connection, watchlist).values(symbol=body.symbol).on_conflict_do_nothing())
            if not result.rowcount:
                raise HTTPException(409, "Symbol is already on the watchlist")
        return body

    def remove(request, table, predicate):
        with workspaces.for_request(request).begin() as connection:
            if not connection.execute(delete(table).where(predicate)).rowcount:
                raise HTTPException(404, "Resource not found")
        return {"removed": True}

    @app.delete("/api/watchlist/{symbol}")
    def remove_watchlist(symbol: str, request: Request):
        return remove(request, watchlist, watchlist.c.symbol == supported_symbol(symbol))

    @app.get("/api/portfolio")
    def portfolio(request: Request):
        with workspaces.for_request(request).connect() as connection:
            return portfolio_rows(connection)

    @app.post("/api/portfolio", status_code=201)
    def add_position(body: PositionInput, request: Request):
        with workspaces.for_request(request).begin() as connection:
            row_id = connection.execute(insert(positions).values(**body.model_dump())).inserted_primary_key[0]
        return {"id": row_id, **body.model_dump()}

    @app.delete("/api/portfolio/{id}")
    def remove_position(id: int, request: Request):
        return remove(request, positions, positions.c.id == id)

    @app.get("/api/alerts")
    def list_alerts(request: Request):
        with workspaces.for_request(request).connect() as connection:
            rows = [dict(row) for row in connection.execute(select(alerts).order_by(alerts.c.id)).mappings()]
            events = [dict(row) for row in connection.execute(select(alert_events).order_by(alert_events.c.id.desc())).mappings()]
        return {"alerts": rows, "events": events}

    @app.post("/api/alerts", status_code=201)
    def add_alert(body: AlertInput, request: Request):
        with workspaces.for_request(request).begin() as connection:
            row_id = connection.execute(insert(alerts).values(**body.model_dump())).inserted_primary_key[0]
        return {"id": row_id, **body.model_dump(), "active": True}

    @app.post("/api/alerts/evaluate")
    def evaluate(request: Request):
        evaluate_alerts(workspaces.for_request(request), alert_quote)
        return list_alerts(request)

    @app.delete("/api/alerts/{id}")
    def remove_alert(id: int, request: Request):
        return remove(request, alerts, alerts.c.id == id)

    @app.get("/api/reports")
    def reports(request: Request):
        holdings = portfolio(request)
        ranked = rank_stocks()
        valued = [row for row in holdings if row["market_value"] is not None]
        return {
            "generated_at": now(), "currency": "INR", "simulated": True,
            "position_count": len(holdings), "valued_positions": len(valued),
            "cost_basis": sum(row["cost_basis"] for row in holdings),
            "market_value": sum(row["market_value"] for row in valued) if valued or not holdings else None,
            "unrealized_pl": sum(row["unrealized_pl"] for row in valued) if valued or not holdings else None,
            "ranked_count": len(ranked), "top_ranked": ranked[:5],
            "is_stale": True,
        }

    @app.get("/", include_in_schema=False)
    def dashboard(request: Request):
        page = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8-sig")
        member_id = request.state.member_id
        record = credentials(auth_database, member_id)
        storage_key = record["storage_key"] if member_id else "0"
        welcome = getattr(request.state, "sign_in_briefing", False)
        first_name = ""
        if welcome:
            login = record["email"] or os.getenv("VANGUARD_LOGIN_USERNAME", "")
            part = re.match(r"[^\W\d_]+", login)
            if part and len(part[0]) <= 40:
                first_name = part[0].capitalize()
        return HTMLResponse(page.replace("{{workspace_member}}", str(member_id))
                            .replace("{{workspace_storage_key}}", storage_key)
                            .replace("{{sign_in_briefing}}", "yes" if welcome else "no")
                            .replace("{{first_name}}", first_name))

    app.mount("/assets", StaticFiles(directory=ROOT / "frontend", check_dir=False), name="assets")
    return app


app = create_app()
