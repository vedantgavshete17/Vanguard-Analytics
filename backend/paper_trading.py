"""Record simulated fills against the workspace's cached daily prices."""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import delete, insert, select, update

from backend.database import paper_trades, positions
from backend.position_alerts import reconcile_paper
from backend.schemas import PaperTradeInput
from market_data import get_stock_quote


def sell_positions(connection, symbol, quantity, price):
    lots = connection.execute(select(positions).where(
        positions.c.symbol == symbol,
    ).order_by(positions.c.id)).mappings().all()
    if sum(Decimal(str(lot["quantity"])) for lot in lots) < quantity:
        raise HTTPException(409, "Not enough shares in the simulated portfolio")
    remaining = Decimal(quantity)
    realized = Decimal(0)
    for lot in lots:
        amount = Decimal(str(lot["quantity"]))
        sold = min(amount, remaining)
        condition = positions.c.id == lot["id"]
        if sold == amount:
            connection.execute(delete(positions).where(condition))
        else:
            connection.execute(update(positions).where(condition).values(quantity=float(amount - sold)))
        realized += sold * (price - Decimal(str(lot["average_cost"])))
        remaining -= sold
        if remaining == 0:
            break
    return float(realized)


def trade_router(engine, workspace_for=None, alert_quote=get_stock_quote):
    router = APIRouter(prefix="/api/portfolio/trades")

    @router.get("")
    def list_trades(request: Request):
        database = workspace_for(request) if workspace_for else engine
        with database.connect() as connection:
            trades = connection.execute(select(paper_trades).order_by(paper_trades.c.id.desc())).mappings()
            return [dict(trade) for trade in trades]

    @router.post("", status_code=201)
    def place_trade(body: PaperTradeInput, request: Request):
        order = body.model_dump(mode="json")
        database = workspace_for(request) if workspace_for else engine
        with database.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            existing = connection.execute(select(paper_trades).where(
                paper_trades.c.request_id == order["request_id"],
            )).mappings().first()
            if existing:
                if any(existing[key] != value for key, value in order.items()):
                    raise HTTPException(409, "Trade request ID already belongs to another order")
                return dict(existing)
            try:
                quote = get_stock_quote(body.symbol)
            except FileNotFoundError as error:
                raise HTTPException(503, "No cached price is available for this stock") from error
            price = Decimal(str(quote["price"]))
            realized = None
            if body.side == "buy":
                connection.execute(insert(positions).values(
                    symbol=body.symbol, quantity=body.quantity, average_cost=float(price),
                ))
            else:
                realized = sell_positions(connection, body.symbol, body.quantity, price)
            record = {
                **order, "price": float(price), "as_of": quote["as_of"],
                "created_at": datetime.now(timezone.utc).isoformat(), "realized_pl": realized,
            }
            result = connection.execute(insert(paper_trades).values(**record))
            reconcile_paper(connection, alert_quote)
            return {**record, "id": result.inserted_primary_key[0]}

    return router
