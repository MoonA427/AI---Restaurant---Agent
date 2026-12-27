"""Rule tests: no AI and no API key needed.  Run:  python -m pytest -q

The clock is frozen at Tuesday 2027-01-12 10:00 so the date checks give the same result every day.
"""
import csv
from datetime import datetime

import pytest

from agent.factory import make_service

NOW = datetime(2027, 1, 12, 10, 0)      # a Tuesday
FRIDAY = "2027-01-15"
MONDAY = "2027-01-18"                    # restaurant is closed


@pytest.fixture
def svc(tmp_path):
    return make_service(tmp_path, now=lambda: NOW)


def good_quote(svc, **overrides):
    args = dict(name="Ali Khan", email="ali@example.com", address="House 12, Street 4",
                area="Clifton", items=[("Chicken Biryani", 2), ("Garlic Naan", 3)])
    args.update(overrides)
    return svc.quote_order(**args)


# ----------------------------------------------------------------------- orders
def test_order_total_includes_delivery_fee(svc):
    q = good_quote(svc)
    assert q["ok"]
    assert q["subtotal"] == 2 * 950 + 3 * 150      # 2350
    assert q["total"] == 2350 + 150                # Clifton fee


def test_order_is_saved_only_after_confirmation(svc):
    q = good_quote(svc)
    assert svc.store.read("orders") == []          # quoting saves nothing
    placed = svc.place_order(q)
    assert placed["order_id"] == "ORD-1001"
    row = svc.store.read("orders")[0]
    assert row["items"] == "Chicken Biryani; Garlic Naan" and row["quantity"] == "2; 3"
    assert row["total"] == "2500" and row["status"] == "confirmed"


def test_confirm_without_quote_is_refused(svc):
    assert not svc.place_order(None)["ok"]


@pytest.mark.parametrize("email", ["ali", "ali@", "ali@example", "a li@example.com"])
def test_invalid_email_rejected(svc, email):
    q = good_quote(svc, email=email)
    assert not q["ok"] and "not a valid email" in q["error"]


@pytest.mark.parametrize("qty", [0, -1, 21])
def test_invalid_quantity_rejected(svc, qty):
    assert not good_quote(svc, items=[("Chicken Biryani", qty)])["ok"]


def test_item_not_on_menu_gets_suggestion(svc):
    q = good_quote(svc, items=[("Chiken Biryani", 2)])
    assert not q["ok"] and "Chicken Biryani" in q["error"]
    assert not good_quote(svc, items=[("Pizza", 2)])["ok"]


def test_area_outside_delivery_zone(svc):
    q = good_quote(svc, area="Bahria Town")
    assert not q["ok"] and "do not deliver" in q["error"]


def test_minimum_order(svc):
    q = good_quote(svc, items=[("Soft Drink", 2)])
    assert not q["ok"] and "minimum order" in q["error"]


def test_other_customers_order_is_hidden(svc):
    order_id = svc.place_order(good_quote(svc))["order_id"]
    assert svc.order_status(order_id, "ali@example.com")["ok"]
    stranger = svc.order_status(order_id, "someone@else.com")
    assert not stranger["ok"] and "Ali" not in stranger["error"]
    assert not svc.cancel_order(order_id, "someone@else.com")["ok"]


def test_cancel_order_only_while_confirmed(svc):
    order_id = svc.place_order(good_quote(svc))["order_id"]
    assert svc.cancel_order(order_id, "ali@example.com")["ok"]
    assert not svc.cancel_order(order_id, "ali@example.com")["ok"]   # already cancelled


# ----------------------------------------------------------------- reservations
def book(svc, party=2, time="19:00", day=FRIDAY, email="sara@example.com"):
    return svc.book_table("Sara", email, day, time, party)


def test_booking_picks_smallest_table(svc):
    r = book(svc, party=3)
    assert r["ok"] and r["table_no"] == "T3" and r["reservation_id"] == "RES-1001"
    assert r["time"] == "19:00-20:30"


def test_double_booking_uses_next_table_then_refuses(svc):
    assert book(svc, party=2)["table_no"] == "T1"
    assert book(svc, party=2, time="19:30")["table_no"] == "T2"     # overlaps T1, so T2
    # all tables big enough for 6 or more: T5, T6
    assert book(svc, party=6)["table_no"] == "T5"
    assert book(svc, party=6, time="20:00")["table_no"] == "T6"
    full = book(svc, party=6, time="19:45")
    assert not full["ok"] and full["suggested_times"]
    # the same table is never booked twice for overlapping times
    rows = [r for r in svc.store.read("reservations") if r["table_no"] == "T5"]
    assert len(rows) == 1


def test_booking_after_90_minutes_is_allowed(svc):
    assert book(svc, party=8, time="18:00")["table_no"] == "T6"
    assert book(svc, party=8, time="19:30")["table_no"] == "T6"     # starts exactly when the first ends


def test_past_date_rejected(svc):
    r = book(svc, day="2027-01-10")
    assert not r["ok"] and "past" in r["error"]


def test_closed_day_and_closed_hours_rejected(svc):
    assert "closed" in book(svc, day=MONDAY)["error"]
    late = book(svc, time="22:30")                                   # Friday closes 23:30
    assert not late["ok"] and "latest start time is 22:00" in late["error"]
    assert not book(svc, time="11:00")["ok"]


def test_party_too_large(svc):
    assert not book(svc, party=9)["ok"]


def test_cancelled_booking_frees_the_table(svc):
    first = book(svc, party=8)
    assert not book(svc, party=8, time="19:30")["ok"]
    assert svc.cancel_reservation(first["reservation_id"], "sara@example.com")["ok"]
    assert book(svc, party=8, time="19:30")["ok"]


def test_availability_check_does_not_book(svc):
    a = svc.check_availability(FRIDAY, "7:00 PM", 4)
    assert a["available"] and a["table_no"] == "T3" and a["time"] == "19:00"
    assert svc.store.read("reservations") == []


# ------------------------------------------------------------------- complaints
def test_complaint_with_wrong_order_id_is_refused(svc):
    r = svc.file_complaint("ORD-9999", "ali@example.com", "Food was cold")
    assert not r["ok"]
    assert svc.store.read("complaints") == []


def test_complaint_is_recorded(svc):
    order_id = svc.place_order(good_quote(svc))["order_id"]
    r = svc.file_complaint(order_id.lower(), "ALI@example.com", "Biryani was cold")
    assert r["ok"] and r["complaint_id"] == "CMP-1001" and r["order_id"] == order_id
    assert svc.store.read("complaints")[0]["status"] == "open"


def test_csv_formula_injection_is_neutralised(svc):
    q = good_quote(svc, name="=HYPERLINK(\"http://x\")")
    svc.place_order(q)
    with open(svc.store.path("orders"), newline="", encoding="utf-8") as f:
        assert next(csv.DictReader(f))["name"].startswith("'=")
