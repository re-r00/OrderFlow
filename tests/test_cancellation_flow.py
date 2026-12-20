import json
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

import main as app
import orders
from customers import load_customers
from products import load_products


def replace_first_order(directory, record):
    path = directory / "orders.json"
    values = json.loads(path.read_text(encoding="utf-8"))
    values[0] = record
    path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("status", ["NEW", "PAID", "PROCESSING"])
@pytest.mark.parametrize("payment_method", orders.PAYMENT_METHODS)
def test_confirmed_cancellation_persists_only_status(
    data_directory, order_factory, now, monkeypatch, provide_input, capsys, status, payment_method
):
    replace_first_order(data_directory, order_factory(status=status, payment_method=payment_method))
    original = deepcopy(orders.load_orders())
    other_files = {name: (data_directory / name).read_bytes() for name in ("customers.json", "products.json")}
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)
    provide_input(" ord-9001 ", " taK ")

    app.handle_order_cancellation()

    expected = deepcopy(original)
    expected[0]["status"] = "CANCELLED"
    assert orders.load_orders() == expected
    for name, content in other_files.items():
        assert (data_directory / name).read_bytes() == content
    output = capsys.readouterr().out
    assert "Anulowano zamówienie ORD-9001" in output
    assert ("ręczny zwrot" in output) is (payment_method != "CASH_ON_DELIVERY")
    assert ("Jeżeli" in output) is (payment_method != "CASH_ON_DELIVERY" and status != "PAID")


@pytest.mark.parametrize("confirmation", ["", "NIE", "yes", "TAK?"])
def test_no_confirmation_never_saves(data_directory, monkeypatch, provide_input, confirmation):
    path = data_directory / "orders.json"
    before = path.read_bytes()
    save = Mock()
    monkeypatch.setattr(app, "save_orders", save)
    provide_input("ORD-9001", confirmation)

    app.handle_order_cancellation()

    save.assert_not_called()
    assert path.read_bytes() == before


@pytest.mark.parametrize("interruption", [EOFError, KeyboardInterrupt])
@pytest.mark.parametrize("during_confirmation", [False, True])
def test_interruption_never_saves(
    data_directory, monkeypatch, provide_input, capsys, interruption, during_confirmation
):
    before = (data_directory / "orders.json").read_bytes()
    save = Mock()
    monkeypatch.setattr(app, "save_orders", save)
    responses = ["ORD-9001", interruption()] if during_confirmation else [interruption()]
    provide_input(*responses)

    app.handle_order_cancellation()

    save.assert_not_called()
    assert (data_directory / "orders.json").read_bytes() == before
    assert "bez anulowania" in capsys.readouterr().out


@pytest.mark.parametrize("order_id,expected", [("42", "format"), ("", "format"), ("ORD-9999", "Nie znaleziono")])
def test_invalid_or_missing_order_never_saves(data_directory, monkeypatch, provide_input, capsys, order_id, expected):
    save = Mock()
    monkeypatch.setattr(app, "save_orders", save)
    provide_input(order_id)

    app.handle_order_cancellation()

    save.assert_not_called()
    assert expected in capsys.readouterr().out


@pytest.mark.parametrize("status", ["SHIPPED", "DELIVERED", "CANCELLED"])
def test_forbidden_status_does_not_ask_for_confirmation(
    data_directory, order_factory, monkeypatch, provide_input, capsys, status
):
    replace_first_order(data_directory, order_factory(status=status))
    before = (data_directory / "orders.json").read_bytes()
    save = Mock()
    monkeypatch.setattr(app, "save_orders", save)
    provide_input("ORD-9001")

    app.handle_order_cancellation()

    save.assert_not_called()
    assert (data_directory / "orders.json").read_bytes() == before
    assert status in capsys.readouterr().out


@pytest.mark.parametrize("status,limit", [("PAID", 30), ("PROCESSING", 15)])
def test_limit_expiring_during_confirmation_never_saves(
    data_directory, order_factory, now, monkeypatch, provide_input, capsys, status, limit
):
    replace_first_order(data_directory, order_factory(status=status, age=timedelta(minutes=limit, seconds=-1)))
    before = (data_directory / "orders.json").read_bytes()
    clock_values = iter([now, now + timedelta(seconds=2)])
    monkeypatch.setattr(orders, "get_current_datetime", lambda: next(clock_values))
    save = Mock()
    monkeypatch.setattr(app, "save_orders", save)
    provide_input("ORD-9001", "TAK")

    app.handle_order_cancellation()

    save.assert_not_called()
    assert (data_directory / "orders.json").read_bytes() == before
    assert "Przekroczono limit" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["PAID", "PROCESSING"])
@pytest.mark.parametrize("date_case", ["empty", "invalid", "future"])
def test_invalid_dates_do_not_change_files(
    data_directory, order_factory, now, monkeypatch, provide_input, capsys, status, date_case
):
    record = order_factory(status=status)
    record["created_at"] = {"empty": "", "invalid": "bad", "future": (now + timedelta(seconds=1)).isoformat()}[date_case]
    replace_first_order(data_directory, record)
    before = (data_directory / "orders.json").read_bytes()
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)
    provide_input("ORD-9001")

    app.handle_order_cancellation()

    assert (data_directory / "orders.json").read_bytes() == before
    output = capsys.readouterr().out
    assert "Anulowano zamówienie" not in output
    assert "datę" in output or "Data utworzenia" in output


@pytest.mark.parametrize("failure_point", ["write", "replace"])
def test_write_failure_preserves_memory_and_disk_and_does_not_report_success(
    data_directory, order_factory, now, monkeypatch, provide_input, capsys, failure_point
):
    replace_first_order(data_directory, order_factory(status="PAID", payment_method="CARD"))
    original_list = orders.load_orders()
    original_records = deepcopy(original_list)
    before = (data_directory / "orders.json").read_bytes()
    monkeypatch.setattr(app, "load_orders", lambda: original_list)
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)
    original_open = Path.open
    original_replace = Path.replace

    def fail_open(path, *args, **kwargs):
        if path == data_directory / "orders.json.tmp":
            raise OSError("Simulated write failure")
        return original_open(path, *args, **kwargs)

    def fail_replace(path, *args, **kwargs):
        if path == data_directory / "orders.json.tmp":
            raise OSError("Simulated replace failure")
        return original_replace(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open" if failure_point == "write" else "replace", fail_open if failure_point == "write" else fail_replace)
    provide_input("6", "ORD-9001", "TAK", "0")

    app.main()

    assert original_list == original_records
    assert (data_directory / "orders.json").read_bytes() == before
    output = capsys.readouterr().out
    assert "Nie można zapisać" in output
    assert "Anulowano zamówienie" not in output
    assert "ręczny zwrot" not in output


@pytest.mark.parametrize("contents", [None, "not-json", "{}"])
def test_read_errors_are_reported_without_success(data_directory, provide_input, capsys, contents):
    path = data_directory / "orders.json"
    if contents is None:
        path.unlink()
    else:
        path.write_text(contents, encoding="utf-8")
    provide_input("6", "ORD-9001", "0")

    app.main()

    output = capsys.readouterr().out
    assert "Błąd danych" in output
    assert "Anulowano zamówienie" not in output


def test_repeated_request_does_not_save_twice(data_directory, provide_input, capsys):
    provide_input("ORD-9001", "TAK")
    app.handle_order_cancellation()
    path = data_directory / "orders.json"
    after_success = path.read_bytes()
    provide_input("ORD-9001")

    app.handle_order_cancellation()

    assert path.read_bytes() == after_success
    assert "Nie można anulować zamówienia w statusie CANCELLED" in capsys.readouterr().out


def test_cancelled_order_remains_visible_with_historical_prices(data_directory, provide_input, capsys):
    before = orders.build_order_report(orders.load_orders())
    provide_input("ORD-9001", "TAK")
    app.handle_order_cancellation()
    capsys.readouterr()
    loaded = orders.load_orders()
    report = orders.build_order_report(loaded)

    assert report["order_count"] == before["order_count"]
    assert report["total_value"] == before["total_value"]
    assert report["status_counts"]["NEW"] == before["status_counts"]["NEW"] - 1
    assert report["status_counts"]["CANCELLED"] == before["status_counts"]["CANCELLED"] + 1
    assert report["status_values"]["CANCELLED"] == pytest.approx(395.7)
    orders.display_order_list(loaded, load_customers())
    orders.display_order_details(loaded[0], load_customers()[0], load_products())
    orders.display_order_report(loaded)
    output = capsys.readouterr().out
    assert "ORD-9001" in output
    assert "CANCELLED" in output
    assert "329.90" in output
    assert "395.70" in output
    assert "9999.99" not in output


def test_standard_status_change_and_creation_are_preserved(order_factory, now, monkeypatch):
    order = order_factory(status="DELIVERED")
    orders.change_order_status(order, "NEW")
    assert order["status"] == "NEW"
    cancelled = orders.cancel_order(order, now)
    with pytest.raises(ValueError, match="anulowanego"):
        orders.change_order_status(cancelled, "NEW")
    assert "CANCELLED" not in orders.MANAGEABLE_ORDER_STATUSES
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)
    new_order = orders.create_order([], "CUS-001", deepcopy(order["items"]), "CARD", "COURIER")
    assert new_order["status"] == "NEW"
    assert new_order["total"] == 395.7
    assert new_order["created_at"] == now.isoformat(timespec="seconds")


def test_menu_dispatches_cancellation(data_directory, provide_input, capsys):
    provide_input("6", "ORD-9001", "TAK", "0")

    app.main()

    assert orders.load_orders()[0]["status"] == "CANCELLED"
    assert "6. Anuluj zamówienie" in capsys.readouterr().out
