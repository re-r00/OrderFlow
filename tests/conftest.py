import json
from datetime import datetime, timedelta

import pytest

import storage


@pytest.fixture
def now():
    return datetime(2026, 12, 20, 12, 0, 0)


@pytest.fixture
def order_factory(now):
    def make_order(
        status="NEW",
        age=timedelta(minutes=1),
        payment_method="CASH_ON_DELIVERY",
        delivery_method="COURIER",
        order_id="ORD-9001",
    ):
        return {
            "id": order_id,
            "customer_id": "CUS-001",
            "created_at": (now - age).isoformat(),
            "status": status,
            "payment_method": payment_method,
            "delivery_method": delivery_method,
            "items": [
                {"product_id": "PRD-001", "quantity": 1, "unit_price": 329.9},
                {"product_id": "PRD-002", "quantity": 2, "unit_price": 32.9},
            ],
            "total": 395.7,
        }

    return make_order


@pytest.fixture
def data_directory(tmp_path, monkeypatch, order_factory):
    records = [
        order_factory(),
        order_factory(status="PAID", payment_method="TRANSFER", order_id="ORD-9002"),
    ]
    customers = [
        {"id": "CUS-001", "first_name": "Jan", "last_name": "Testowy", "email": "jan@example.com"}
    ]
    products = [
        {"id": "PRD-001", "name": "Produkt A", "category": "Test", "price": 9999.99, "available": True},
        {"id": "PRD-002", "name": "Produkt B", "category": "Test", "price": 9999.99, "available": False},
    ]
    for filename, values in (
        ("orders.json", records),
        ("customers.json", customers),
        ("products.json", products),
    ):
        (tmp_path / filename).write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(storage, "DATA_DIRECTORY", tmp_path)
    return tmp_path


@pytest.fixture
def provide_input(monkeypatch):
    def configure(*responses):
        values = iter(responses)

        def read(prompt):
            value = next(values)
            if isinstance(value, BaseException):
                raise value
            return value

        monkeypatch.setattr("builtins.input", read)

    return configure
