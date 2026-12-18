"""Read-only price monitoring for open paper and Kite holdings."""

import asyncio
import logging
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, Column, Float, Integer, String, Table, delete, func, insert, select

from backend.database import lock_workspace, upsert, metadata, positions
from market_data import STOCKS

logger = logging.getLogger(__name__)
POLL_SECONDS = 10

settings = Table("position_alert_settings", metadata,
    Column("id", Integer, primary_key=True), Column("paper", Float), Column("kite", Float))
gain_settings = Table("position_gain_settings", metadata,
    Column("id", Integer, primary_key=True), Column("paper", Float), Column("kite", Float))
review_positions = Table("position_alert_review", metadata,
    Column("source", String, primary_key=True), Column("symbol", String, primary_key=True),
    Column("quantity", Float, nullable=False), Column("cost", Float, nullable=False),
    Column("price", Float),
)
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
        lock_workspace(connection)
        previous = connection.execute(select(health).where(health.c.source == source)).mappings().first()
        interrupted = bool(previous and now - previous["last_check"] > 3 * POLL_SECONDS)
        values = {
            "last_check": now,
            "last_success": now if status == "ok" else previous["last_success"] if previous else None,
            "status": status,
            "interruptions": (previous["interruptions"] if previous else 0) + int(interrupted),
            "last_interruption": now if interrupted else previous["last_interruption"] if previous else None,
        }
        connection.execute(upsert(connection, health).values(source=source, **values)
            .on_conflict_do_update(index_elements=[health.c.source], set_=values))


class PositionAlertSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paper: Annotated[float, Field(gt=0, lt=100, allow_inf_nan=False)] | None
    kite: Annotated[float, Field(gt=0, lt=100, allow_inf_nan=False)] | None
    paper_gain: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)] | None = None
    kite_gain: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)] | None = None


def preferences(connection):
    def fields(table):
        row = connection.execute(select(table.c.paper, table.c.kite)).mappings().first()
        return dict(row) if row else {"paper": None, "kite": None}
    return {**fields(settings), **{f"{key}_gain": value for key, value in fields(gain_settings).items()}}


def paper_positions(connection):
    quantity = func.sum(positions.c.quantity)
    cost = func.sum(positions.c.quantity * positions.c.average_cost) / quantity
    return {symbol: (qty, avg) for symbol, qty, avg in connection.execute(
        select(positions.c.symbol, quantity, cost).group_by(positions.c.symbol),
    )}


def price_or_none(quote, symbol):
    try:
        value = quote(symbol)
        price = Decimal(str(value["price"] if isinstance(value, dict) else value))
        return price if price.is_finite() and price > 0 else None
    except (ValueError, KeyError, TypeError, InvalidOperation, FileNotFoundError):
        return None


def sync(connection, source, holdings, percentage, quotes, *, gain=False):
    key = f"{source} (gain)" if gain else source
    holdings = holdings if percentage is not None else {}
    existing = {row["symbol"]: row for row in connection.execute(
        select(monitors).where(monitors.c.source == key),
    ).mappings()}
    for symbol in existing.keys() - holdings.keys():
        connection.execute(delete(monitors).where(monitors.c.source == key, monitors.c.symbol == symbol))
    for symbol, (_, cost) in holdings.items():
        factor = Decimal(str(percentage)) / 100
        threshold = Decimal(str(cost)) * (1 + factor if gain else 1 - factor)
        previous = existing.get(symbol)
        changed = not previous or previous["cost"] != cost or previous["threshold"] != float(threshold)
        triggered = bool(previous and previous["triggered"] and not changed)
        price = quotes.get(symbol)
        if not triggered and price is not None and (price >= threshold if gain else price <= threshold):
            connection.execute(insert(events).values(
                source=key, symbol=symbol, threshold=float(threshold), observed_price=float(price),
                triggered_at=datetime.now(timezone.utc).isoformat(),
            ))
            triggered = True
        values = {"cost": cost, "threshold": float(threshold), "triggered": triggered}
        if changed or previous["triggered"] != triggered:
            connection.execute(upsert(connection, monitors).values(source=key, symbol=symbol, **values)
                .on_conflict_do_update(index_elements=[monitors.c.source, monitors.c.symbol], set_=values))


def sync_positions(connection, source, holdings, drop, gain, quotes):
    for percentage, is_gain in ((drop, False), (gain, True)):
        sync(connection, source, holdings, percentage, quotes, gain=is_gain)
    existing = set(connection.scalars(select(review_positions.c.symbol).where(review_positions.c.source == source)))
    for symbol in existing - holdings.keys():
        connection.execute(delete(review_positions).where(review_positions.c.source == source, review_positions.c.symbol == symbol))
    for symbol, (quantity, cost) in holdings.items():
        price = quotes.get(symbol)
        record = {"quantity": quantity, "cost": cost, "price": float(price) if price is not None else None}
        connection.execute(upsert(connection, review_positions).values(source=source, symbol=symbol, **record)
            .on_conflict_do_update(index_elements=[review_positions.c.source, review_positions.c.symbol], set_=record))


def reconcile_paper(connection, quote):
    values = preferences(connection)
    if values["paper"] is None and values["paper_gain"] is None:
        return
    holdings = paper_positions(connection)
    quotes = {symbol: price_or_none(quote, symbol) for symbol in holdings}
    sync_positions(connection, "Paper", holdings, values["paper"], values["paper_gain"], quotes)
    return "quotes_unavailable" if any(price is None for price in quotes.values()) else "ok"


def evaluate_paper(engine, quote):
    with engine.begin() as connection:
        lock_workspace(connection)
        return reconcile_paper(connection, quote)


def kite_positions(kite):
    if kite.request("/user/profile")["user_id"] != kite.account:
        raise ValueError("Kite account does not match configuration")
    delivery, intraday = {}, {}
    for row in kite.request("/portfolio/holdings"):
        symbol = row["tradingsymbol"]
        if symbol in STOCKS and row["exchange"] == "NSE" and not row["discrepancy"]:
            if row["quantity"] + row["t1_quantity"] > row["used_quantity"] and row["average_price"] > 0:
                delivery[symbol] = (row["quantity"] + row["t1_quantity"] - row["used_quantity"], float(row["average_price"]))
    for row in kite.request("/portfolio/positions")["net"]:
        symbol = row["tradingsymbol"]
        if symbol not in STOCKS or row["exchange"] != "NSE" or row["quantity"] <= 0 or row["average_price"] <= 0:
            continue
        if row["product"] == "MIS":
            intraday[symbol] = (row["quantity"], float(row["average_price"]))
        elif row["product"] == "CNC":
            delivery.setdefault(symbol, (row["quantity"], float(row["average_price"])))
    return {"Kite delivery": delivery, "Kite intraday": intraday}


def evaluate_kite(engine, kite):
    with engine.connect() as connection:
        values = preferences(connection)
        if values["kite"] is None and values["kite_gain"] is None:
            return
    snapshots = kite_positions(kite)
    quotes = {}
    for symbol in set().union(*snapshots.values()):
        try:
            quotes[symbol] = price_or_none(kite.quote, symbol)
        except Exception:
            logger.warning("Kite price unavailable for %s", symbol)
    with engine.begin() as connection:
        lock_workspace(connection)
        values = preferences(connection)
        if values["kite"] is not None or values["kite_gain"] is not None:
            for source, holdings in snapshots.items():
                sync_positions(connection, source, holdings, values["kite"], values["kite_gain"], quotes)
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
        try:
            await asyncio.to_thread(poll)
        except Exception:
            logger.exception("Could not load workspaces for alert monitoring")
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
                "review": [dict(row) for row in connection.execute(select(review_positions)).mappings()],
                "events": [dict(row) for row in connection.execute(select(events).order_by(events.c.id.desc()).limit(100)).mappings()],
            }

    @router.post("")
    def save(body: PositionAlertSettings, request: Request):
        if (body.kite is not None or body.kite_gain is not None) and (not kite_available or request.state.member_id):
            raise HTTPException(403, "Kite monitoring requires the connected owner account")
        database = workspace_for(request)
        values = body.model_dump(exclude_unset=True)
        with database.begin() as connection:
            lock_workspace(connection)
            enabled = {**preferences(connection), **values}
            for table, suffix in ((settings, ""), (gain_settings, "_gain")):
                params = {source: enabled[source + suffix] for source in ("paper", "kite")}
                connection.execute(upsert(connection, table).values(id=1, **params)
                    .on_conflict_do_update(index_elements=[table.c.id], set_=params))
                for source, names in (("paper", ("Paper",)), ("kite", ("Kite delivery", "Kite intraday"))):
                    if params[source] is None:
                        keys = [f"{name} (gain)" if suffix else name for name in names]
                        connection.execute(delete(monitors).where(monitors.c.source.in_(keys)))
            if enabled["paper"] is None and enabled["paper_gain"] is None:
                connection.execute(delete(review_positions).where(review_positions.c.source == "Paper"))
            if enabled["kite"] is None and enabled["kite_gain"] is None:
                connection.execute(delete(review_positions).where(review_positions.c.source != "Paper"))
        evaluate_paper(database, quote)
        return enabled

    return router
