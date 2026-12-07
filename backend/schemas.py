from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from market_data import STOCKS

PositiveAmount = Annotated[float, Field(gt=0, le=1e12, allow_inf_nan=False, strict=True)]


class SymbolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str

    @field_validator("symbol")
    @classmethod
    def validate_symbol(cls, value):
        symbol = value.strip().upper()
        if symbol not in STOCKS:
            raise ValueError("Unsupported NSE symbol")
        return symbol


class PositionInput(SymbolInput):
    quantity: PositiveAmount
    average_cost: PositiveAmount


class PaperTradeInput(SymbolInput):
    side: Literal["buy", "sell"]
    quantity: Annotated[int, Field(strict=True, gt=0, le=1_000_000)]
    request_id: UUID


class AlertInput(SymbolInput):
    direction: Literal["above", "below"]
    threshold: PositiveAmount


class Quote(BaseModel):
    symbol: str
    name: str | None
    price: float | None
    change_pct: float | None
    currency: Literal["INR"]
    as_of: str | None
    source: str | None
    is_stale: bool


class HistoryRecord(BaseModel):
    symbol: str
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class HistoryResponse(BaseModel):
    symbol: str
    currency: Literal["INR"]
    source: str
    as_of: str
    is_stale: bool
    records: list[HistoryRecord]


class ScreenerRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    symbol: str
    score: int
    rank: int
    components: dict[str, int]
    as_of: str
    status: Literal["ok"]
    is_stale: bool
