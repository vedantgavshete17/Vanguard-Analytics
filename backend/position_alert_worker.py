"""Run read-only position alerts independently of the Vanguard web process."""

import asyncio
import logging
import os
import signal

from backend.database import default_engine, metadata
from backend.kite_stop_loss import kite_settings
from backend.position_alerts import run_position_alerts
from backend.workspaces import Workspaces
from market_data import get_stock_quote


async def main():
    if os.getenv("VANGUARD_POSITION_ALERT_WORKER") != "external":
        raise RuntimeError("Set VANGUARD_POSITION_ALERT_WORKER=external for the web app and the alert process")
    logging.basicConfig(level=logging.INFO)
    engine = default_engine()
    metadata.create_all(engine)
    workspaces = Workspaces(engine)
    kite, _, _ = kite_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def stop_worker(_signal, _frame):
        loop.call_soon_threadsafe(stop.set)

    signal.signal(signal.SIGINT, stop_worker)
    signal.signal(signal.SIGTERM, stop_worker)
    try:
        await run_position_alerts(workspaces, get_stock_quote, kite, stop)
    finally:
        if kite:
            kite.client.close()
        workspaces.dispose()
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
