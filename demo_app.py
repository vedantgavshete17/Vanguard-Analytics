"""Conference-only entry point using synthetic market data and an in-process broker."""

import asyncio
import logging
import os
import random
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from fastapi.responses import RedirectResponse

PORT = os.getenv("PORT")
password = os.getenv("VANGUARD_DEMO_PASSWORD")
if PORT and not password:
    raise RuntimeError("Set VANGUARD_DEMO_PASSWORD for hosted deployment")
if not password:
    password = secrets.token_urlsafe(14)
    print(f"Local demo sign-in: reviewer / {password}", flush=True)

for key in ("KITE_API_KEY", "KITE_ACCESS_TOKEN", "KITE_USER_ID", "VANGUARD_KITE_CONTROL_TOKEN",
            "VANGUARD_GOOGLE_CLIENT_ID", "VANGUARD_GOOGLE_CLIENT_SECRET", "VANGUARD_GOOGLE_EMAIL",
            "VANGUARD_GOOGLE_REDIRECT_URI"):
    os.environ[key] = ""
os.environ.update(VANGUARD_KITE_LIVE="false", VANGUARD_LOGIN_USERNAME="reviewer",
                  VANGUARD_LOGIN_PASSWORD=password,
                  VANGUARD_DB_PATH=str(Path(tempfile.mkdtemp(prefix="vanguard-conference-")) / "reviewer.sqlite3"))

from backend import main
from market_data import STOCKS, get_stock_quote


TICK_SECONDS = 3
STARTED_AT = datetime.now(timezone.utc)
STARTED_CLOCK = time.monotonic()


@lru_cache(maxsize=20)
def reference_price(symbol):
    return get_stock_quote(symbol)["price"]


def current_tick():
    return int((time.monotonic() - STARTED_CLOCK) // TICK_SECONDS)


def demo_quote(symbol, tick=None):
    tick = current_tick() if tick is None else tick
    random_tick = random.Random(f"vanguard-demo:{symbol}:{tick}")
    price = round(reference_price(symbol) * (1 + random_tick.uniform(-.008, .008)), 2)
    return {
        "symbol": symbol,
        "price": price,
        "as_of": (STARTED_AT + timedelta(seconds=tick * TICK_SECONDS)).isoformat(),
        "source": "synthetic_tick",
    }


class DemoBroker:
    account = "CONFERENCE-DEMO"
    client = SimpleNamespace(close=lambda: None)

    def request(self, path):
        if path != "/user/profile":
            raise ValueError("Only the simulated account is available")
        return {"user_id": self.account}

    def quote(self, symbol):
        return demo_quote(symbol)["price"]

    def protection(self, rule):
        return None, "SELL" if rule["side"] == "long" else "BUY"

    def submit(self, rule, side, price):
        raise AssertionError("Conference mode never submits broker orders")


main.kite_settings = lambda: (DemoBroker(), "reviewer-demo", False)
engine = main.default_engine()
app = main.create_app(engine, alert_quote=demo_quote)
application_lifespan = app.router.lifespan_context
logger = logging.getLogger(__name__)


async def watch_demo_alerts(stop):
    while not stop.is_set():
        tick = current_tick()
        try:
            await asyncio.to_thread(main.evaluate_alerts, engine, lambda symbol: demo_quote(symbol, tick))
        except Exception:
            logger.exception("Simulated price alert evaluation failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=TICK_SECONDS)
        except TimeoutError:
            pass


@asynccontextmanager
async def demo_lifespan(application):
    async with application_lifespan(application):
        stop = asyncio.Event()
        alert_worker = asyncio.create_task(watch_demo_alerts(stop))
        try:
            yield
        finally:
            stop.set()
            await alert_worker


app.router.lifespan_context = demo_lifespan


@app.get("/api/demo/quotes")
def quote_stream():
    tick = current_tick()
    return [demo_quote(symbol, tick) for symbol in STOCKS]


@app.get("/api/demo/quote/{symbol}")
def quote_preview(symbol: str):
    return demo_quote(main.supported_symbol(symbol))


@app.middleware("http")
async def conference_only(request, call_next):
    if request.url.path == "/account/sign-in":
        return RedirectResponse("/#settings", status_code=303)
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0" if PORT else "127.0.0.1", port=int(PORT or 8010), workers=1,
                forwarded_allow_ips="*" if PORT else "127.0.0.1")
