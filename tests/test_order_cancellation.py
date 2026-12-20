from copy import deepcopy
from datetime import timedelta

import pytest

import orders
from orders import cancel_order, get_cancellation_payment_message, validate_order_cancellation


@pytest.mark.parametrize("age", [timedelta(0), timedelta(minutes=1), timedelta(days=500)])
def test_new_can_be_cancelled_regardless_of_age(order_factory, now, age):
    order = order_factory(age=age)
    original = deepcopy(order)

    result = cancel_order(order, now)

    assert result == {**original, "status": "CANCELLED"}
    assert order == original


@pytest.mark.parametrize(
    "status,age_seconds,allowed",
    [
        ("PAID", 0, True),
        ("PAID", 1799, True),
        ("PAID", 1800, True),
        ("PAID", 1801, False),
        ("PROCESSING", 0, True),
        ("PROCESSING", 899, True),
        ("PROCESSING", 900, True),
        ("PROCESSING", 901, False),
    ],
)
def test_time_boundaries(order_factory, now, status, age_seconds, allowed):
    order = order_factory(status=status, age=timedelta(seconds=age_seconds))
    original = deepcopy(order)

    if allowed:
        assert cancel_order(order, now)["status"] == "CANCELLED"
    else:
        with pytest.raises(ValueError, match="Przekroczono limit"):
            cancel_order(order, now)
    assert order == original


@pytest.mark.parametrize("status,limit", [("PAID", 30), ("PROCESSING", 15)])
def test_time_limit_is_not_rounded(order_factory, now, status, limit):
    order = order_factory(status=status, age=timedelta(minutes=limit, microseconds=1))

    with pytest.raises(ValueError, match="Przekroczono limit"):
        cancel_order(order, now)


@pytest.mark.parametrize("status", ["SHIPPED", "DELIVERED", "CANCELLED"])
def test_forbidden_statuses_are_unchanged(order_factory, now, status):
    order = order_factory(status=status)
    original = deepcopy(order)

    with pytest.raises(ValueError, match=status):
        cancel_order(order, now)
    assert order == original


def test_repeated_cancellation_is_rejected(order_factory, now):
    cancelled = cancel_order(order_factory(), now)
    original = deepcopy(cancelled)

    with pytest.raises(ValueError, match="CANCELLED"):
        cancel_order(cancelled, now)
    assert cancelled == original


@pytest.mark.parametrize("status", ["PAID", "PROCESSING"])
@pytest.mark.parametrize("created_at", ["", "not-a-date", None, 123])
def test_invalid_dates_are_rejected_without_mutation(order_factory, now, status, created_at):
    order = order_factory(status=status)
    order["created_at"] = created_at
    original = deepcopy(order)

    with pytest.raises(ValueError, match="niepoprawną datę"):
        cancel_order(order, now)
    assert order == original


@pytest.mark.parametrize("status", ["PAID", "PROCESSING"])
def test_missing_date_is_a_readable_error(order_factory, now, status):
    order = order_factory(status=status)
    del order["created_at"]

    with pytest.raises(ValueError, match="niepoprawną datę"):
        cancel_order(order, now)


@pytest.mark.parametrize("status", ["PAID", "PROCESSING"])
def test_future_date_is_rejected_as_inconsistent_data(order_factory, now, status):
    order = order_factory(status=status, age=timedelta(seconds=-1))
    original = deepcopy(order)

    with pytest.raises(ValueError, match="przyszłość"):
        cancel_order(order, now)
    assert order == original


def test_new_does_not_apply_time_validation(order_factory, now):
    order = order_factory(age=timedelta(days=-1))

    assert cancel_order(order, now)["status"] == "CANCELLED"


@pytest.mark.parametrize("status", ["PAID", "PROCESSING"])
def test_timezone_dates_have_a_readable_error(order_factory, now, status):
    order = order_factory(status=status)
    order["created_at"] += "+00:00"

    with pytest.raises(ValueError, match="strefy czasowej"):
        cancel_order(order, now)


@pytest.mark.parametrize("status", [None, "", "UNKNOWN"])
def test_unknown_status_is_a_readable_error(order_factory, now, status):
    order = order_factory(status=status)

    with pytest.raises(ValueError, match="status"):
        cancel_order(order, now)


def test_default_clock_uses_existing_time_provider(order_factory, now, monkeypatch):
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)
    order = order_factory(status="PAID", age=timedelta(minutes=30))

    assert cancel_order(order)["status"] == "CANCELLED"


@pytest.mark.parametrize("status", ["NEW", "PAID", "PROCESSING"])
@pytest.mark.parametrize("payment_method", orders.PAYMENT_METHODS)
@pytest.mark.parametrize("delivery_method", orders.DELIVERY_METHODS)
def test_payment_and_delivery_do_not_block_cancellation(
    order_factory, now, status, payment_method, delivery_method
):
    order = order_factory(status=status, payment_method=payment_method, delivery_method=delivery_method)

    assert cancel_order(order, now)["status"] == "CANCELLED"


@pytest.mark.parametrize("status", ["NEW", "PAID", "PROCESSING"])
@pytest.mark.parametrize("payment_method", ["CARD", "TRANSFER"])
def test_payment_message_distinguishes_payment_evidence(order_factory, status, payment_method):
    order = order_factory(status=status, payment_method=payment_method)
    original = deepcopy(order)

    message = get_cancellation_payment_message(order)

    assert payment_method in message
    assert "ręczny zwrot" in message
    assert "nie wykonuje automatycznego zwrotu" in message
    assert ("Jeżeli" in message) is (status != "PAID")
    assert order == original


@pytest.mark.parametrize("status", ["NEW", "PAID", "PROCESSING"])
def test_cash_on_delivery_has_no_refund_message(order_factory, status):
    assert get_cancellation_payment_message(order_factory(status=status)) is None


@pytest.mark.parametrize("payment_method", [None, "UNKNOWN"])
def test_unknown_payment_method_is_a_readable_error(order_factory, payment_method):
    with pytest.raises(ValueError, match="metodę płatności"):
        get_cancellation_payment_message(order_factory(payment_method=payment_method))


def test_validation_never_changes_the_order(order_factory, now):
    order = order_factory(status="PAID")
    original = deepcopy(order)

    validate_order_cancellation(order, now)

    assert order == original
