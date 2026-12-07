from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.database import make_engine, metadata
from backend.kite_stop_loss import Kite, evaluate, kite_router


@pytest.fixture
def stop_loss(tmp_path):
    engine = make_engine(tmp_path / "kite.sqlite3")
    metadata.create_all(engine)
    app = FastAPI()
    app.include_router(kite_router(engine, "control-secret", "ACCOUNT", True))
    client = TestClient(app, headers={"Authorization": "Bearer control-secret"})
    broker = Mock(account="ACCOUNT")
    broker.request.return_value = {"user_id": "ACCOUNT"}
    broker.quote.return_value = 100
    broker.protection.return_value = (None, "SELL")
    broker.submit.return_value = "kite-123"
    return engine, client, broker


@pytest.mark.parametrize("product", ["MIS", "CNC"])
def test_countdown_submits_once(stop_loss, product):
    engine, client, broker = stop_loss
    path = "/api/kite/stop-loss"
    body = {
        "symbol": "TCS", "product": product, "direction": "above",
        "threshold": 99, "quantity": 2, "delay_seconds": 10,
        "stop_price": 95, "limit_price": 94,
    }
    assert client.post(path, json=body).status_code == 201
    assert client.post(path, json=body).status_code == 409
    evaluate(engine, broker, True, clock=lambda: 1000)
    assert client.get(path).json()["rules"][0]["deadline"] == 1010
    evaluate(engine, broker, True, clock=lambda: 1009)
    broker.submit.assert_not_called()
    evaluate(engine, broker, True, clock=lambda: 1010)
    evaluate(engine, broker, True, clock=lambda: 1011)
    broker.submit.assert_called_once()
    result = client.get(path).json()["rules"][0]
    assert (result["state"], result["broker_id"]) == ("submitted", "kite-123")


def test_existing_exit_order_suppresses_submission(stop_loss):
    engine, client, broker = stop_loss
    path = "/api/kite/stop-loss"
    assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    client.post(path, json={
        "symbol": "TCS", "product": "MIS", "direction": "above",
        "threshold": 99, "quantity": 2, "delay_seconds": 10,
        "stop_price": 95, "limit_price": 94,
    })
    evaluate(engine, broker, True, clock=lambda: 1000)
    broker.protection.return_value = ("existing_order", None)
    evaluate(engine, broker, True, clock=lambda: 1010)
    broker.submit.assert_not_called()
    assert client.get(path).json()["rules"][0]["detail"] == "existing_order"


@pytest.mark.parametrize("product,endpoint", [("MIS", "/orders/regular"), ("CNC", "/gtt/triggers")])
def test_uses_correct_kite_endpoint(product, endpoint):
    kite = Kite("key", "token", "ACCOUNT")
    kite.client.close()
    kite.request = Mock(return_value={"order_id": "order", "trigger_id": 123})
    kite.submit({
        "id": 1, "symbol": "TCS", "product": product,
        "quantity": 2, "limit_price": 94, "stop_price": 95,
    }, "SELL", 100)
    assert kite.request.call_args.args == (endpoint,)
