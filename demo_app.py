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

PORT = os.getenv("PORT")
owner_db = os.getenv("VANGUARD_DEMO_OWNER_DB")
if owner_db and PORT:
    raise RuntimeError("The original account database can only be used with a local demo")
if owner_db and not Path(owner_db).is_file():
    raise RuntimeError("The original account database does not exist")

# A hosted restart must never silently switch users to an empty SQLite database.
if PORT and not os.getenv("DATABASE_URL"):
    raise RuntimeError("Hosted Vanguard requires DATABASE_URL for durable accounts")
if owner_db and os.getenv("DATABASE_URL"):
    raise RuntimeError("Linked local credentials cannot be mixed with hosted data")
os.environ["VANGUARD_DB_SCHEMA"] = "vanguard_demo"
state_directory = os.getenv("VANGUARD_DEMO_STATE_DIR")
if not os.getenv("DATABASE_URL"):
    state_path = Path(state_directory) if state_directory else Path(tempfile.mkdtemp(prefix="vanguard-conference-"))
    state_path.mkdir(parents=True, exist_ok=True)
    os.environ["VANGUARD_DB_PATH"] = str(state_path / "reviewer.sqlite3")

password = os.getenv("VANGUARD_DEMO_PASSWORD")
if PORT and not password:
    raise RuntimeError("Set VANGUARD_DEMO_PASSWORD for hosted deployment")
if not password and not owner_db:
    password = secrets.token_urlsafe(14)
    print("Local demo ready. Create a temporary account at /signup.", flush=True)

for key in ("KITE_API_KEY", "KITE_ACCESS_TOKEN", "KITE_USER_ID", "VANGUARD_KITE_CONTROL_TOKEN",
            "VANGUARD_GOOGLE_CLIENT_ID", "VANGUARD_GOOGLE_CLIENT_SECRET", "VANGUARD_GOOGLE_EMAIL",
            "VANGUARD_GOOGLE_REDIRECT_URI"):
    os.environ[key] = ""
os.environ.update(VANGUARD_KITE_LIVE="false",
                  VANGUARD_LOGIN_USERNAME="" if owner_db else "reviewer",
                  VANGUARD_LOGIN_PASSWORD="" if owner_db else password)

# No external inference in the public conference deployment.
os.environ["VANGUARD_AI_ENABLED"] = "false" if PORT else os.getenv("VANGUARD_AI_ENABLED", "false")

from backend import main
from backend.database import make_engine
from backend.kite_stop_loss import evaluate as evaluate_stop_loss
import market_data
from market_data import STOCKS, get_stock_quote


TICK_SECONDS = 3
STARTED_AT = datetime.now(timezone.utc)
STARTED_CLOCK = time.monotonic()


@lru_cache(maxsize=20)
def _cached_close(symbol, revision):
    return get_stock_quote(symbol)["price"]


def reference_price(symbol):
    if symbol not in STOCKS:
        raise ValueError("Unsupported symbol")
    path = market_data.DATA_DIR / (symbol + ".csv")
    stat = path.stat()
    return _cached_close(symbol, (stat.st_ino, stat.st_size, stat.st_mtime_ns))


reference_price.cache_clear = _cached_close.cache_clear
reference_price.cache_info = _cached_close.cache_info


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
auth_engine = make_engine(Path(owner_db).resolve()) if owner_db else None
app = main.create_app(engine, alert_quote=demo_quote, auth_engine=auth_engine, demo=True)
application_lifespan = app.router.lifespan_context
logger = logging.getLogger(__name__)


def evaluate_workspaces(tick):
    broker = DemoBroker()
    for workspace in app.state.workspaces.all():
        try:
            main.evaluate_alerts(workspace, lambda symbol: demo_quote(symbol, tick))
            evaluate_stop_loss(workspace, broker, live=False)
        except Exception:
            logger.exception("Simulated alert evaluation failed for a workspace")


async def watch_demo_alerts(stop):
    while not stop.is_set():
        tick = current_tick()
        try:
            await asyncio.to_thread(evaluate_workspaces, tick)
        except Exception:
            logger.exception("Workspace discovery failed. Retrying on next tick.")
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
            if auth_engine is not None:
                auth_engine.dispose()


app.router.lifespan_context = demo_lifespan


@app.get("/api/demo/quotes")
def quote_stream():
    tick = current_tick()
    quotes = []
    for symbol in STOCKS:
        try:
            quotes.append(demo_quote(symbol, tick))
        except (OSError, ValueError):
            continue
    return quotes


@app.get("/api/demo/quote/{symbol}")
def quote_preview(symbol: str):
    return demo_quote(main.supported_symbol(symbol))


@app.middleware("http")
async def conference_only(request, call_next):
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    commit = os.getenv("RENDER_GIT_COMMIT", "")
    if len(commit) == 40 and all(char in "0123456789abcdef" for char in commit):
        response.headers["X-Vanguard-Commit"] = commit
    return response


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0" if PORT else "127.0.0.1", port=int(PORT or 8010), workers=1,
                forwarded_allow_ips="*" if PORT else "127.0.0.1")
