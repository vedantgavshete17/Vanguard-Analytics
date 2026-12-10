"""Read-only price-drop monitoring for open paper and Kite holdings."""

import asyncio
import logging
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, Column, Float, Integer, String, Table, delete, func, insert, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from backend.database import metadata, positions
from market_data import STOCKS

logger = logging.getLogger(__name__)
POLL_SECONDS = 10

settings = Table("position_alert_settings", metadata,
    Column("id", Integer, primary_key=True), Column("paper", Float), Column("kite", Float))
monitors = Table("position_alert_monitor", metadata,
    Column("source", String, primary_key=True), Column("symbol", String, primary_key=True),
    Column("cost", Float, nullable=False), Column("threshold", Float, nullable=False),
    Column("triggered", Boolean, nullable=False))
events = Table("position_alert_event", metadata,
    Column("id", Integer, primary_key=True), Column("source", String, nullable=False),
    Column("symbol", String, nullable=False), Column("threshold", Float, nullable=False),
    Column("observed_price", Float, nullable=False), Column("triggered_at", String, nullable=False))


health = Table("position_alert_health", metadata,
    Column("source", String, primary_key=True), Column("last_check", Float, nullable=False),
    Column("last_success", Float), Column("status", String, nullable=False),
    Column("interruptions", Integer, nullable=False), Column("last_interruption", Float),
)


def record_check(engine, source, status):
    now = time.time()
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        previous = connection.execute(select(health).where(health.c.source == source)).mappings().first()
        interrupted = bool(previous and now - previous["last_check"] > 3 * POLL_SECONDS)
        values = {
            "last_check": now,
            "last_success": now if status == "ok" else previous["last_success"] if previous else None,
            "status": status,
            "interruptions": (previous["interruptions"] if previous else 0) + int(interrupted),
            "last_interruption": now if interrupted else previous["last_interruption"] if previous else None,
        }
        connection.execute(sqlite_insert(health).values(source=source, **values)
            .on_conflict_do_update(index_elements=[health.c.source], set_=values))


class PositionAlertSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paper: Annotated[float, Field(gt=0, lt=100, allow_inf_nan=False)] | None
    kite: Annotated[float, Field(gt=0, lt=100, allow_inf_nan=False)] | None


def preferences(connection):
    row = connection.execute(select(settings.c.paper, settings.c.kite)).mappings().first()
    return dict(row) if row else {"paper": None, "kite": None}


def paper_positions(connection):
    quantity = func.sum(positions.c.quantity)
    cost = func.sum(positions.c.quantity * positions.c.average_cost) / quantity
    return dict(connection.execute(select(positions.c.symbol, cost).group_by(positions.c.symbol)).all())


def price_or_none(quote, symbol):
    try:
        value = quote(symbol)
        price = Decimal(str(value["price"] if isinstance(value, dict) else value))
        return price if price.is_finite() and price > 0 else None
    except (ValueError, KeyError, TypeError, InvalidOperation, FileNotFoundError):
        return None


def sync(connection, source, holdings, drop, quotes):
    existing = {row["symbol"]: row for row in connection.execute(
        select(monitors).where(monitors.c.source == source),
    ).mappings()}
    for symbol in existing.keys() - holdings.keys():
        connection.execute(delete(monitors).where(monitors.c.source == source, monitors.c.symbol == symbol))
    for symbol, cost in holdings.items():
        threshold = Decimal(str(cost)) * (1 - Decimal(str(drop)) / 100)
        previous = existing.get(symbol)
        changed = not previous or previous["cost"] != cost or previous["threshold"] != float(threshold)
        triggered = bool(previous and previous["triggered"] and not changed)
        price = quotes.get(symbol)
        if not triggered and price is not None and price <= threshold:
            connection.execute(insert(events).values(
                source=source, symbol=symbol, threshold=float(threshold), observed_price=float(price),
                triggered_at=datetime.now(timezone.utc).isoformat(),
            ))
            triggered = True
        values = {"cost": cost, "threshold": float(threshold), "triggered": triggered}
        if changed or previous["triggered"] != triggered:
            connection.execute(sqlite_insert(monitors).values(source=source, symbol=symbol, **values)
                .on_conflict_do_update(index_elements=[monitors.c.source, monitors.c.symbol], set_=values))


def reconcile_paper(connection, quote):
    drop = preferences(connection)["paper"]
    if drop is None:
        return
    holdings = paper_positions(connection)
    quotes = {symbol: price_or_none(quote, symbol) for symbol in holdings}
    sync(connection, "Paper", holdings, drop, quotes)
    return "quotes_unavailable" if any(price is None for price in quotes.values()) else "ok"


def evaluate_paper(engine, quote):
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        return reconcile_paper(connection, quote)


def kite_positions(kite):
    if kite.request("/user/profile")["user_id"] != kite.account:
        raise ValueError("Kite account does not match configuration")
    delivery, intraday = {}, {}
    for row in kite.request("/portfolio/holdings"):
        symbol = row["tradingsymbol"]
        if symbol in STOCKS and row["exchange"] == "NSE" and not row["discrepancy"]:
            if row["quantity"] + row["t1_quantity"] > row["used_quantity"] and row["average_price"] > 0:
                delivery[symbol] = float(row["average_price"])
    for row in kite.request("/portfolio/positions")["net"]:
        symbol = row["tradingsymbol"]
        if symbol not in STOCKS or row["exchange"] != "NSE" or row["quantity"] <= 0 or row["average_price"] <= 0:
            continue
        if row["product"] == "MIS":
            intraday[symbol] = float(row["average_price"])
        elif row["product"] == "CNC":
            delivery.setdefault(symbol, float(row["average_price"]))
    return {"Kite delivery": delivery, "Kite intraday": intraday}


def evaluate_kite(engine, kite):
    with engine.connect() as connection:
        if preferences(connection)["kite"] is None:
            return
    snapshots = kite_positions(kite)
    quotes = {}
    for symbol in set().union(*snapshots.values()):
        try:
            quotes[symbol] = price_or_none(kite.quote, symbol)
        except Exception:
            logger.warning("Kite price unavailable for %s", symbol)
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        drop = preferences(connection)["kite"]
        if drop is not None:
            for source, holdings in snapshots.items():
                sync(connection, source, holdings, drop, quotes)
            return "quotes_unavailable" if any(price is None for price in quotes.values()) else "ok"


async def run_position_alerts(workspaces, quote, kite, stop):
    def check(engine, source, evaluate):
        try:
            status = evaluate()
        except Exception as error:
            logger.warning("%s position monitoring failed (%s)", source, type(error).__name__)
            status = "check_failed"
        if status:
            try:
                record_check(engine, source, status)
            except Exception:
                logger.exception("Could not persist %s position monitoring health", source)

    def poll():
        for engine in workspaces.all():
            check(engine, "Paper", lambda: evaluate_paper(engine, quote))
        if kite:
            check(workspaces.owner_engine, "Kite", lambda: evaluate_kite(workspaces.owner_engine, kite))

    while not stop.is_set():
        await asyncio.to_thread(poll)
        try:
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
        except TimeoutError:
            pass


def position_alert_router(workspace_for, kite_available, quote):
    router = APIRouter(prefix="/api/position-alerts")

    @router.get("")
    def read(request: Request):
        with workspace_for(request).connect() as connection:
            return {
                "settings": preferences(connection), "kite_available": kite_available and not request.state.member_id,
                "server_time": time.time(),
                "poll_seconds": POLL_SECONDS,
                "health": [dict(row) for row in connection.execute(select(health)).mappings()],
                "monitors": [dict(row) for row in connection.execute(select(monitors)).mappings()],
                "events": [dict(row) for row in connection.execute(select(events).order_by(events.c.id.desc()).limit(100)).mappings()],
            }

    @router.post("")
    def save(body: PositionAlertSettings, request: Request):
        if body.kite is not None and (not kite_available or request.state.member_id):
            raise HTTPException(403, "Kite monitoring requires the connected owner account")
        database = workspace_for(request)
        values = body.model_dump()
        with database.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            connection.execute(sqlite_insert(settings).values(id=1, **values)
                .on_conflict_do_update(index_elements=[settings.c.id], set_=values))
            if body.paper is None:
                connection.execute(delete(monitors).where(monitors.c.source == "Paper"))
            if body.kite is None:
                connection.execute(delete(monitors).where(monitors.c.source != "Paper"))
        evaluate_paper(database, quote)
        return values

    return router
