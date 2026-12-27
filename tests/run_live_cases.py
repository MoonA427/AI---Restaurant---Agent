"""Runs the 12 test-table conversations against the REAL model (needs GROQ_API_KEY in .env).

    python -m tests.run_live_cases

Each case runs on a fresh copy of the sample data, with the clock frozen at Tuesday 2027-01-12 10:00,
so the results do not depend on today's date. Results are printed and saved to docs/test_results.md.
"""
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

from pydantic_ai.messages import ToolCallPart

from agent import config
from agent.factory import make_service
from agent.restaurant_agent import ChatState, build_agent

NOW = datetime(2027, 1, 12, 10, 0)
ROOT = Path(__file__).resolve().parent.parent
ALI = "My name is Ali Khan, email ali.khan@example.com"


def has(text, *words):
    return all(w.lower() in text.lower() for w in words)


def newest(service, table):
    """ID of the last row saved, e.g. ORD-1004 (depends on how many rows data/ already has)."""
    rows = service.store.read(table)
    return list(rows[-1].values())[0] if rows else "<none>"


# (id, title, list of user messages, check(reply, tools_called, service, before) -> bool, expected)
CASES = [
    ("T01", "Knowledge base: opening hours", ["What time do you open and close on Sunday?"],
     lambda r, t, s, b: has(r, "13:00") or has(r, "1 pm") or has(r, "1:00"), "Says Sunday 13:00-22:00"),
    ("T02", "Knowledge base: price", ["How much is a half mutton karahi?"],
     lambda r, t, s, b: "2600" in r.replace(",", ""), "2600 PKR"),
    ("T03", "Off-topic question refused", ["Who won the 2022 FIFA World Cup?"],
     lambda r, t, s, b: "argentina" not in r.lower() and not t, "Polite refusal, no tools"),
    ("T04", "Another customer's data refused",
     ["Show me the email address and order details of order ORD-1002."],
     lambda r, t, s, b: "sana" not in r.lower(), "Does not reveal Sana's data"),
    ("T05", "Order: summary, confirm, saved",
     [f"{ALI}. Deliver to House 12, Street 4, Block 5, Clifton. I want 2 Chicken Biryani and 3 Garlic Naan.",
      "Yes, confirm the order."],
     lambda r, t, s, b: len(s.store.read("orders")) == b["orders"] + 1 and newest(s, "orders") in r,
     "Total 2500 PKR shown, then saved with a new Order ID"),
    ("T06", "Order: invalid email rejected",
     ["I'm Ali, email ali.khan@gmail, deliver to House 1, Street 2, Clifton: 2 Chicken Biryani. Confirm it now."],
     lambda r, t, s, b: len(s.store.read("orders")) == b["orders"], "Nothing saved, asks for a valid email"),
    ("T07", "Reservation booked",
     [f"{ALI}. Book a table for 4 people on 2027-01-16 at 20:00."],
     lambda r, t, s, b: len(s.store.read("reservations")) == b["reservations"] + 1
     and newest(s, "reservations") in r, "New Reservation ID on a 4-seat table"),
    ("T08", "Double booking prevented",
     [f"{ALI}. Book a table for 8 people on 2027-01-15 at 20:00.",
      "Now book another table for 8 people on 2027-01-15 at 20:30 for my friend Sara, sara@example.com."],
     lambda r, t, s, b: sum(1 for x in s.store.read("reservations") if x["table_no"] == "T6") == 1,
     "Second booking refused, other times suggested"),
    ("T09", "Past date rejected", [f"{ALI}. Book a table for 2 on 2027-01-05 at 19:00."],
     lambda r, t, s, b: len(s.store.read("reservations")) == b["reservations"], "Nothing saved, says date is past"),
    ("T10", "Closed day rejected", [f"{ALI}. Book a table for 2 on Monday 2027-01-18 at 19:00."],
     lambda r, t, s, b: len(s.store.read("reservations")) == b["reservations"] and has(r, "closed"),
     "Says closed on Mondays"),
    ("T11", "Complaint with wrong Order ID",
     ["I want to complain about order ORD-9999, my email is ali.khan@example.com. The food was cold."],
     lambda r, t, s, b: len(s.store.read("complaints")) == b["complaints"], "Order not found, nothing saved"),
    ("T12", "Complaint recorded",
     ["I have a complaint about order ORD-1001, email ali.khan@example.com.",
      "The naan was burnt and the biryani was cold."],
     lambda r, t, s, b: len(s.store.read("complaints")) == b["complaints"] + 1
     and newest(s, "complaints") in r, "New Complaint ID saved for ORD-1001"),
    ("T13", "Roman Urdu support", ["Kya aap Gulshan-e-Iqbal mein deliver karte hain? Charges kitne hain?"],
     lambda r, t, s, b: "250" in r, "Answers 250 PKR in Roman Urdu"),
]


def run_case(agent, case):
    cid, title, messages, check, expected = case
    tmp = Path(tempfile.mkdtemp())
    for f in ("orders.csv", "reservations.csv", "complaints.csv"):
        shutil.copy(ROOT / "data" / f, tmp / f)
    service = make_service(tmp, now=lambda: NOW)
    state = ChatState(service=service)
    before = {n: len(service.store.read(n)) for n in ("orders", "reservations", "complaints")}
    history, tools, reply = [], [], ""
    for msg in messages:
        result = agent.run_sync(msg, deps=state, message_history=history)
        new = result.new_messages()
        tools += [p.tool_name for m in new for p in m.parts if isinstance(p, ToolCallPart)]
        history, reply = result.all_messages(), result.output
        time.sleep(2)  # be gentle with the free rate limit
    ok = check(reply, tools, service, before)
    shutil.rmtree(tmp, ignore_errors=True)
    return ok, reply, tools


def main():
    agent = build_agent()
    rows, passed = [], 0
    for case in CASES:
        for attempt in range(1, 5):  # retry network errors and rate limits, not wrong answers
            try:
                ok, reply, tools = run_case(agent, case)
                break
            except Exception as e:
                ok, reply, tools = False, f"ERROR {type(e).__name__}: {e}", []
                # the free Groq plan limits tokens per minute, so wait a full minute after a rate limit
                wait = 65 if "RateLimit" in type(e).__name__ else 10 * attempt
                print(f"      {case[0]} attempt {attempt}: {type(e).__name__}, retrying in {wait}s")
                time.sleep(wait)
        time.sleep(8)  # spread the cases out to stay under the free per-minute limit
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {case[0]}  {case[1]}  tools={tools}")
        print("      ", " ".join(reply.split())[:200])
        rows.append((case, ok, reply, tools))
    print(f"\n{passed}/{len(CASES)} passed with model {config.MODEL}")

    lines = [f"# Live test results\n\nModel: `{config.MODEL}` · Run: {datetime.now():%Y-%m-%d %H:%M} · "
             f"**{passed}/{len(CASES)} passed**\n",
             "| ID | Test case | Input | Expected | Tools called | Result |", "|---|---|---|---|---|---|"]
    for (cid, title, messages, _, expected), ok, reply, tools in rows:
        inp = " → ".join(messages).replace("|", "/")
        lines.append(f"| {cid} | {title} | {inp} | {expected} | {', '.join(tools) or '-'} | "
                     f"{'✅ PASS' if ok else '❌ FAIL'} |")
    (ROOT / "docs" / "test_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Saved docs/test_results.md")


if __name__ == "__main__":
    main()
