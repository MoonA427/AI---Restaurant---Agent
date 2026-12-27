"""Business rules for orders, reservations and complaints.

Everything here is plain Python with no AI, so the rules (validation, prices, no double booking,
privacy checks) are always enforced, whatever the language model says. Each method returns a dict:
{"ok": True, ...} on success, or {"ok": False, "error": "..."} with a message for the customer.
"""
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import config
from .knowledge import DAYS, KnowledgeBase
from .store import CsvStore, clean

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
CANCELLABLE_ORDER_STATUS = {"confirmed"}
ORDER_STATUSES = ["confirmed", "preparing", "out for delivery", "delivered", "cancelled"]
NOT_FOUND_OR_NOT_YOURS = ("I could not find a {kind} with that ID and email address. "
                          "Please check both and try again.")


class BookingError(Exception):
    pass


def fail(message: str, **extra) -> dict:
    return {"ok": False, "error": message, **extra}


def valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email.strip()))


def parse_date(value: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            pass
    return None


def parse_time(value: str) -> time | None:
    for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p"):
        try:
            return datetime.strptime(value.strip().upper(), fmt).time()
        except ValueError:
            pass
    return None


def minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def hhmm(total_minutes: int) -> str:
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


class RestaurantService:
    def __init__(self, kb: KnowledgeBase, store: CsvStore, now=None):
        self.kb = kb
        self.store = store
        # `now` can be replaced in tests to freeze the clock
        self._now = now or (lambda: datetime.now(ZoneInfo(config.TIMEZONE)).replace(tzinfo=None))

    def now(self) -> datetime:
        return self._now()

    def timestamp(self) -> str:
        return self.now().strftime("%Y-%m-%d %H:%M")

    # ------------------------------------------------------------------ orders
    def quote_order(self, name: str, email: str, address: str, area: str, items: list[tuple[str, int]]) -> dict:
        """Check an order and work out the total. Nothing is saved yet."""
        errors = []
        if not name.strip():
            errors.append("Please tell me your name.")
        if not valid_email(email):
            errors.append(f"'{email}' is not a valid email address.")
        if len(address.strip()) < 5:
            errors.append("Please give a full delivery address (house number and street).")
        delivery = self.kb.find_area(area)
        if not delivery:
            errors.append(f"Sorry, we do not deliver to '{area}'. We deliver to: "
                          + ", ".join(a.name for a in self.kb.areas.values()) + ".")
        if not items:
            errors.append("Please tell me which items you want to order.")

        lines = []
        for item_name, qty in items:
            item = self.kb.find_item(item_name)
            if not item:
                hint = self.kb.suggest_items(item_name)
                errors.append(f"'{item_name}' is not on our menu."
                              + (f" Did you mean: {', '.join(hint)}?" if hint else ""))
                continue
            if not isinstance(qty, int) or not 1 <= qty <= config.MAX_ITEM_QUANTITY:
                errors.append(f"Quantity for {item.name} must be a whole number from 1 to "
                              f"{config.MAX_ITEM_QUANTITY}.")
                continue
            lines.append({"item": item.name, "quantity": qty, "unit_price": item.price,
                          "line_total": item.price * qty})
        if errors:
            return fail(" ".join(errors))

        subtotal = sum(line["line_total"] for line in lines)
        if subtotal < config.MIN_DELIVERY_ORDER:
            return fail(f"The minimum order for delivery is {config.MIN_DELIVERY_ORDER} PKR. "
                        f"Your food total is {subtotal} PKR.")
        return {"ok": True, "name": name.strip(), "email": email.strip().lower(), "address": address.strip(),
                "delivery_area": delivery.name, "lines": lines, "subtotal": subtotal,
                "delivery_fee": delivery.fee, "total": subtotal + delivery.fee, "delivery_time": delivery.eta}

    def place_order(self, quote: dict) -> dict:
        """Save an order that the customer has confirmed."""
        if not quote or not quote.get("ok"):
            return fail("There is no order waiting for confirmation.")
        row = self.store.append("orders", {
            "name": clean(quote["name"]), "email": clean(quote["email"]), "address": clean(quote["address"]),
            "delivery_area": quote["delivery_area"],
            "items": "; ".join(line["item"] for line in quote["lines"]),
            "quantity": "; ".join(str(line["quantity"]) for line in quote["lines"]),
            "total": quote["total"], "status": "confirmed", "created_at": self.timestamp()})
        return {"ok": True, "order_id": row["order_id"], "total": quote["total"],
                "delivery_time": quote["delivery_time"]}

    def _own_record(self, table: str, record_id: str, email: str) -> dict | None:
        """The record only if the email matches, so nobody can see another customer's data."""
        row = self.store.get(table, record_id)
        if row and row["email"].strip().lower() == email.strip().lower():
            return row
        return None

    def order_status(self, order_id: str, email: str) -> dict:
        row = self._own_record("orders", order_id, email)
        if not row:
            return fail(NOT_FOUND_OR_NOT_YOURS.format(kind="order"))
        return {"ok": True, "order_id": row["order_id"], "status": row["status"], "items": row["items"],
                "quantity": row["quantity"], "total": row["total"], "created_at": row["created_at"]}

    def cancel_order(self, order_id: str, email: str) -> dict:
        row = self._own_record("orders", order_id, email)
        if not row:
            return fail(NOT_FOUND_OR_NOT_YOURS.format(kind="order"))
        if row["status"] not in CANCELLABLE_ORDER_STATUS:
            return fail(f"Order {row['order_id']} is '{row['status']}' and can no longer be cancelled.")
        self.store.update("orders", row["order_id"], {"status": "cancelled"})
        return {"ok": True, "order_id": row["order_id"], "status": "cancelled"}

    # ------------------------------------------------------------ reservations
    def _check_slot(self, date_str: str, time_str: str, party_size: int) -> tuple[dict | None, date, int]:
        """Return (error, date, start_minute)."""
        day = parse_date(date_str)
        start = parse_time(time_str)
        if not day:
            return fail(f"'{date_str}' is not a valid date. Please use a format like 2027-01-15."), None, 0
        if not start:
            return fail(f"'{time_str}' is not a valid time. Please use a format like 19:30."), None, 0
        if not isinstance(party_size, int) or party_size < 1:
            return fail("Party size must be at least 1 person."), None, 0
        if party_size > self.kb.max_party_size:
            return fail(f"Our largest table seats {self.kb.max_party_size}. For bigger groups please "
                        "call the restaurant."), None, 0
        now = self.now()
        start_dt = datetime.combine(day, start)
        if start_dt <= now:
            return fail("That date and time is in the past. Please choose a future time."), None, 0
        if day > now.date() + timedelta(days=config.MAX_DAYS_AHEAD):
            return fail(f"Reservations can be made up to {config.MAX_DAYS_AHEAD} days in advance."), None, 0
        hours = self.kb.hours.get(day.weekday())
        if not hours:
            return fail(f"We are closed on {DAYS[day.weekday()]}s. Please choose another day."), None, 0
        open_m, close_m = minutes(hours[0]), minutes(hours[1])
        last_start = close_m - config.BOOKING_MINUTES
        if not open_m <= minutes(start) <= last_start:
            return fail(f"On {DAYS[day.weekday()]}s we are open {hhmm(open_m)}-{hhmm(close_m)}, and a booking "
                        f"lasts {config.BOOKING_MINUTES} minutes, so the latest start time is "
                        f"{hhmm(last_start)}."), None, 0
        return None, day, minutes(start)

    def _free_table(self, rows: list[dict], day: date, start_m: int, party_size: int):
        """Smallest table with enough seats that has no overlapping booking."""
        end_m = start_m + config.BOOKING_MINUTES
        for table in self.kb.tables:
            if table.seats < party_size:
                continue
            clash = False
            for r in rows:
                if r["table_no"] != table.table_no or r["status"] != "confirmed" or r["date"] != day.isoformat():
                    continue
                other_start = minutes(parse_time(r["start_time"]))
                if start_m < other_start + config.BOOKING_MINUTES and other_start < end_m:
                    clash = True
                    break
            if not clash:
                return table
        return None

    def _alternatives(self, rows: list[dict], day: date, start_m: int, party_size: int) -> list[str]:
        open_t, close_t = self.kb.hours[day.weekday()]
        candidates = range(minutes(open_t), minutes(close_t) - config.BOOKING_MINUTES + 1, 30)
        now = self.now()
        free = [m for m in candidates
                if datetime.combine(day, time(m // 60, m % 60)) > now
                and self._free_table(rows, day, m, party_size)]
        return [hhmm(m) for m in sorted(free, key=lambda m: abs(m - start_m))[:3]]

    def check_availability(self, date_str: str, time_str: str, party_size: int) -> dict:
        error, day, start_m = self._check_slot(date_str, time_str, party_size)
        if error:
            return error
        rows = self.store.read("reservations")
        table = self._free_table(rows, day, start_m, party_size)
        if table:
            return {"ok": True, "available": True, "date": day.isoformat(), "time": hhmm(start_m),
                    "table_no": table.table_no, "seats": table.seats}
        return {"ok": True, "available": False, "date": day.isoformat(), "time": hhmm(start_m),
                "suggested_times": self._alternatives(rows, day, start_m, party_size)}

    def book_table(self, name: str, email: str, date_str: str, time_str: str, party_size: int) -> dict:
        if not name.strip():
            return fail("Please tell me the name for the booking.")
        if not valid_email(email):
            return fail(f"'{email}' is not a valid email address.")
        error, day, start_m = self._check_slot(date_str, time_str, party_size)
        if error:
            return error
        booking = {"name": clean(name), "email": clean(email.strip().lower()), "date": day.isoformat(),
                   "start_time": hhmm(start_m), "party_size": party_size, "table_no": "",
                   "status": "confirmed", "created_at": self.timestamp()}

        def pick_table(rows):  # runs under the store lock, so two people cannot get the same table
            table = self._free_table(rows, day, start_m, party_size)
            if not table:
                raise BookingError(rows)
            booking["table_no"] = table.table_no

        try:
            row = self.store.append("reservations", booking, check=pick_table)
        except BookingError as e:
            return fail("Sorry, no table is free for that time.",
                        suggested_times=self._alternatives(e.args[0], day, start_m, party_size))
        end = hhmm(start_m + config.BOOKING_MINUTES)
        return {"ok": True, "reservation_id": row["reservation_id"], "date": day.isoformat(),
                "time": f"{hhmm(start_m)}-{end}", "party_size": party_size, "table_no": row["table_no"]}

    def reservation_details(self, reservation_id: str, email: str) -> dict:
        row = self._own_record("reservations", reservation_id, email)
        if not row:
            return fail(NOT_FOUND_OR_NOT_YOURS.format(kind="reservation"))
        return {"ok": True, **{k: row[k] for k in ("reservation_id", "date", "start_time", "party_size",
                                                     "table_no", "status")}}

    def cancel_reservation(self, reservation_id: str, email: str) -> dict:
        row = self._own_record("reservations", reservation_id, email)
        if not row:
            return fail(NOT_FOUND_OR_NOT_YOURS.format(kind="reservation"))
        if row["status"] == "cancelled":
            return fail(f"Reservation {row['reservation_id']} is already cancelled.")
        self.store.update("reservations", row["reservation_id"], {"status": "cancelled"})
        return {"ok": True, "reservation_id": row["reservation_id"], "status": "cancelled"}

    # -------------------------------------------------------------- complaints
    def verify_order(self, order_id: str, email: str) -> dict:
        row = self._own_record("orders", order_id, email)
        if not row:
            return fail(NOT_FOUND_OR_NOT_YOURS.format(kind="order"))
        return {"ok": True, "order_id": row["order_id"], "items": row["items"], "status": row["status"]}

    def file_complaint(self, order_id: str, email: str, description: str) -> dict:
        check = self.verify_order(order_id, email)
        if not check["ok"]:
            return check
        if len(description.strip()) < 5:
            return fail("Please describe the problem in a few words.")
        row = self.store.append("complaints", {
            "order_id": check["order_id"], "email": clean(email.strip().lower()),
            "description": clean(description), "status": "open", "created_at": self.timestamp()})
        return {"ok": True, "complaint_id": row["complaint_id"], "order_id": check["order_id"]}
