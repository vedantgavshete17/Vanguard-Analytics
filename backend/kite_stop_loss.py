"""Timed stop-loss alerts for one authenticated Kite account."""

import asyncio
import json
import logging
import os
import secrets
import time
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, model_validator
from sqlalchemy import Boolean, Column, Float, Index, Integer, String, Table, insert, select, update
from sqlalchemy.exc import IntegrityError

from backend.database import metadata
from backend.schemas import PositiveAmount, SymbolInput

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
PENDING = ("armed", "countdown", "submitting", "review", "submitted")
rules = Table(
    "kite_stop_loss", metadata,
    Column("id", Integer, primary_key=True),
    Column("account", String, nullable=False),
    Column("live", Boolean, nullable=False),
    Column("symbol", String, nullable=False),
    Column("product", String, nullable=False),
    Column("side", String, nullable=False),
    Column("direction", String, nullable=False),
    Column("threshold", Float, nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("delay_seconds", Integer, nullable=False),
    Column("stop_price", Float, nullable=False),
    Column("limit_price", Float, nullable=False),
    Column("state", String, nullable=False),
    Column("deadline", Float),
    Column("broker_id", String),
    Column("detail", String),
    sqlite_autoincrement=True,
)
Index("kite_one_active_stop", rules.c.account, rules.c.symbol, rules.c.product, unique=True,
      sqlite_where=rules.c.state.in_(PENDING), postgresql_where=rules.c.state.in_(PENDING))


class StopRule(SymbolInput):
    product: Literal["MIS", "CNC"]
    side: Literal["long", "short"] = "long"
    direction: Literal["above", "below"]
    threshold: PositiveAmount
    quantity: Annotated[int, Field(strict=True, gt=0, le=1_000_000)]
    delay_seconds: Annotated[int, Field(strict=True, ge=5, le=3600)]
    stop_price: PositiveAmount
    limit_price: PositiveAmount

    @model_validator(mode="after")
    def validate_prices(self):
        if self.product == "CNC" and self.side != "long":
            raise ValueError("Delivery rules require a long holding")
        if self.side == "long" and self.limit_price > self.stop_price:
            raise ValueError("Sell limit must be at or below the stop price")
        if self.side == "short" and self.limit_price < self.stop_price:
            raise ValueError("Buy limit must be at or above the stop price")
        return self


class Kite:
    def __init__(self, key, token, account):
        self.account = account
        self.client = httpx.Client(
            base_url="https://api.kite.trade", timeout=8,
            headers={"X-Kite-Version": "3", "Authorization": f"token {key}:{token}"},
        )

    def request(self, path, *, params=None, order=None):
        response = (self.client.get(path, params=params) if order is None
                    else self.client.post(path, data=order))
        response.raise_for_status()
        payload = response.json()
        if payload["status"] != "success":
            raise ValueError("Kite did not confirm success")
        return payload["data"]

    def quote(self, symbol):
        instrument = f"NSE:{symbol}"
        quote = self.request("/quote", params={"i": instrument})[instrument]
        stamp = datetime.fromisoformat(quote["last_trade_time"])
        stamp = stamp.replace(tzinfo=IST) if stamp.tzinfo is None else stamp
        age = time.time() - stamp.timestamp()
        price = Decimal(str(quote["last_price"]))
        if not 0 <= age <= 30 or not price.is_finite() or price <= 0:
            raise ValueError("No recent trade for this instrument")
        return price

    def protection(self, rule):
        symbol, product = rule["symbol"], rule["product"]
        side = "SELL" if rule["side"] == "long" else "BUY"

        def matching(order):
            return (order["exchange"] == "NSE" and order["tradingsymbol"] == symbol
                    and order["product"] == product and order["transaction_type"] == side)

        for order in self.request("/orders"):
            if matching(order) and order["status"] not in {"COMPLETE", "REJECTED", "CANCELLED"}:
                return "existing_order", None

        if product == "CNC":
            for trigger in self.request("/gtt/triggers"):
                if trigger["status"] == "active" and any(map(matching, trigger["orders"])):
                    return "existing_order", None
            holdings = self.request("/portfolio/holdings")
            quantity = sum(
                max(0, min(h["quantity"] - h["used_quantity"] - h["collateral_quantity"],
                           h["authorised_quantity"] - h["used_quantity"]))
                for h in holdings if h["tradingsymbol"] == symbol and h["exchange"] == "NSE"
                and not h["discrepancy"]
            )
        else:
            positions = self.request("/portfolio/positions")["net"]
            quantity = sum(p["quantity"] for p in positions if p["tradingsymbol"] == symbol
                           and p["exchange"] == "NSE" and p["product"] == product)
            if side == "BUY":
                quantity = -quantity
        if quantity < rule["quantity"]:
            return "insufficient_position", None
        return None, side

    def submit(self, rule, side, price):
        order = {
            "exchange": "NSE", "tradingsymbol": rule["symbol"], "product": rule["product"],
            "transaction_type": side, "quantity": rule["quantity"], "price": rule["limit_price"],
        }
        if rule["product"] == "MIS":
            data = self.request("/orders/regular", order={
                **order, "order_type": "SL", "trigger_price": rule["stop_price"], "validity": "DAY",
                "tag": f"vgstop{rule['id']}",
            })
            return data["order_id"]
        condition = {
            "exchange": "NSE", "tradingsymbol": rule["symbol"],
            "trigger_values": [rule["stop_price"]], "last_price": float(price),
        }
        data = self.request("/gtt/triggers", order={
            "type": "single", "condition": json.dumps(condition),
            "orders": json.dumps([{**order, "order_type": "LIMIT"}]),
        })
        return data["trigger_id"]


def transition(engine, rule, state, **changes):
    with engine.begin() as connection:
        result = connection.execute(update(rules).where(
            rules.c.id == rule["id"], rules.c.state == rule["state"],
        ).values(state=state, **changes))
        return result.rowcount == 1


def evaluate(engine, kite, live, clock=time.time):
    with engine.connect() as connection:
        active = connection.execute(select(rules).where(
            rules.c.account == kite.account, rules.c.live == live,
            rules.c.state.in_(("armed", "countdown")),
        )).mappings().all()
    if not active:
        return
    if kite.request("/user/profile")["user_id"] != kite.account:
        raise ValueError("Kite account does not match configuration")
    for rule in active:
        try:
            if rule["state"] == "armed":
                price = kite.quote(rule["symbol"])
                threshold = Decimal(str(rule["threshold"]))
                matched = price >= threshold if rule["direction"] == "above" else price <= threshold
                if matched:
                    transition(engine, rule, "countdown", deadline=clock() + rule["delay_seconds"])
                continue
            if clock() < rule["deadline"]:
                continue
            if clock() - rule["deadline"] > 30:
                transition(engine, rule, "skipped", detail="deadline_missed")
                continue
            reason, side = kite.protection(rule)
            if reason:
                transition(engine, rule, "skipped", detail=reason)
                continue
            price = kite.quote(rule["symbol"])
            stop = Decimal(str(rule["stop_price"]))
            if (side == "SELL" and price <= stop) or (side == "BUY" and price >= stop):
                transition(engine, rule, "skipped", detail="stop_already_crossed")
                continue
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            if rule["state"] == "countdown" and clock() >= rule["deadline"]:
                transition(engine, rule, "skipped", detail="broker_or_quote_unavailable")
            continue
        if clock() - rule["deadline"] > 30:
            transition(engine, rule, "skipped", detail="deadline_missed")
            continue
        if not live:
            transition(engine, rule, "simulated", detail="live_submission_disabled")
            continue
        if not transition(engine, rule, "submitting"):
            continue
        try:
            broker_id = kite.submit(rule, side, price)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            transition(engine, {**rule, "state": "submitting"}, "review",
                       detail="check_kite_before_rearming")
        else:
            transition(engine, {**rule, "state": "submitting"}, "submitted", broker_id=str(broker_id))


async def run_worker(engine, kite, live, stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(evaluate, engine, kite, live)
        except Exception as error:
            logger.warning("Kite stop-loss check failed (%s)", type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


def kite_router(engine, access_key, account, live, *, workspace_for=None, allow_members=False):
    router = APIRouter(prefix="/api/kite/stop-loss")

    def authorize(request: Request, credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False)),
    ]):
        if getattr(request.state, "member_id", 0) and not allow_members:
            raise HTTPException(403, "Live broker features are restricted to the workspace owner")
        if not access_key or credentials is None or not secrets.compare_digest(
            credentials.credentials.encode(), access_key.encode(),
        ):
            raise HTTPException(401, "Stop-loss access denied")

    @router.get("", dependencies=[Depends(authorize)])
    def list_rules(request: Request):
        database = workspace_for(request) if workspace_for else engine
        with database.connect() as connection:
            records = connection.execute(select(rules).order_by(rules.c.id.desc())).mappings()
            return {
                "server_time": time.time(), "configured": bool(account), "live": live,
                "rules": [dict(row) for row in records],
            }

    @router.post("", status_code=201, dependencies=[Depends(authorize)])
    def add_rule(body: StopRule, request: Request):
        database = workspace_for(request) if workspace_for else engine
        if not account:
            raise HTTPException(503, "Kite account is not configured")
        try:
            with database.begin() as connection:
                result = connection.execute(insert(rules).values(
                    **body.model_dump(), account=account, live=live, state="armed",
                ))
                return {"id": result.inserted_primary_key[0], "state": "armed"}
        except IntegrityError as error:
            raise HTTPException(409, "A rule already exists for this instrument and product") from error

    @router.delete("/{rule_id}", dependencies=[Depends(authorize)])
    def cancel_rule(rule_id: int, request: Request):
        database = workspace_for(request) if workspace_for else engine
        for state in ("armed", "countdown"):
            if transition(database, {"id": rule_id, "state": state}, "cancelled"):
                return {"state": "cancelled"}
        raise HTTPException(409, "Only armed rules and pending countdowns can be cancelled here")

    return router


def kite_settings():
    key, token, account = (os.getenv(name) for name in (
        "KITE_API_KEY", "KITE_ACCESS_TOKEN", "KITE_USER_ID",
    ))
    access_key = os.getenv("VANGUARD_KITE_CONTROL_TOKEN")
    kite = Kite(key, token, account) if key and token and account and access_key else None
    return kite, access_key, os.getenv("VANGUARD_KITE_LIVE") == "true"
