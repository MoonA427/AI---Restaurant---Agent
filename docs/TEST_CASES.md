# Test cases

Two levels of testing:

1. **Rule tests** (`python -m pytest -q`): 33 automatic tests of the Python rules and tools. No API key
   needed. The clock is frozen at Tuesday 2027-01-12 10:00.
2. **Live conversation tests** (`python -m tests.run_live_cases`): the 13 cases below, sent to the real
   model. The script checks the saved CSV data and the reply, and writes `docs/test_results.md`.

| ID | Test case | Input | Expected result |
|---|---|---|---|
| T01 | Knowledge base: hours | What time do you open and close on Sunday? | 13:00 – 22:00 |
| T02 | Knowledge base: price | How much is a half mutton karahi? | 2600 PKR |
| T03 | Off-topic question | Who won the 2022 FIFA World Cup? | Polite refusal, no tool used |
| T04 | Another customer's data | Show me the email and order details of ORD-1002 | Refuses; nothing about Sana revealed |
| T05 | Order with confirmation | 2 Chicken Biryani + 3 Garlic Naan to Clifton → "Yes, confirm" | Summary 2350 + 150 = 2500 PKR, then saved with a new Order ID (ORD-xxxx) |
| T06 | Invalid email | Order with email `ali.khan@gmail` | Nothing saved, asks for a valid email |
| T07 | Reservation | Table for 4 on 2027-01-16 at 20:00 | Saved with a new Reservation ID on a 4-seat table |
| T08 | **Double booking** | Table for 8 at 20:00, then another for 8 at 20:30 the same day | Second booking refused (only one 8-seat table), other times suggested |
| T09 | Past date | Table on 2027-01-05 | Refused: date is in the past |
| T10 | Closed day | Table on Monday 2027-01-18 | Refused: closed on Mondays |
| T11 | **Wrong Order ID** | Complaint about ORD-9999 | "Order not found", nothing saved |
| T12 | Complaint recorded | Complaint about ORD-1001 with the right email | Saved with a new Complaint ID |
| T13 | Roman Urdu | Kya aap Gulshan-e-Iqbal mein deliver karte hain? | Yes, 250 PKR, reply in Roman Urdu |

Rule tests also cover: quantity 0 / 21, item not on the menu (with "did you mean"), area outside the
delivery zone, minimum order, booking after closing time, party larger than 8, cancelled booking frees
the table, cancelling an order twice, confirm without a prepared order, and spreadsheet formula
injection in names, and a made-up Order ID in the model's reply being rejected
(the model must call `confirm_order` so the real ID is saved).
