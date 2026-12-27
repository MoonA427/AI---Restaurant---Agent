# 🍛 Saffron House — AI Restaurant Agent

A chat agent for a (fictional) restaurant, built with **Pydantic AI** and **Streamlit**. It:

- answers questions from a **knowledge base** (menu, prices, hours, tables, delivery areas, policies),
- takes **food orders**: shows the total, asks for confirmation, then saves it with an Order ID,
- **books tables** for 90 minutes with **no double booking** (picks the smallest free table, or suggests other times),
- records **complaints** after checking that the Order ID exists,
- keeps the **conversation history** and shows the Order / Reservation ID in the sidebar.

Bonus: order status check, cancel orders and reservations, admin dashboard, Roman Urdu support,
live deployment on Streamlit Community Cloud.

## Architecture

```mermaid
flowchart LR
    U[Customer] -->|chat| UI[Streamlit app<br/>app.py]
    UI -->|message + history| AG[Pydantic AI agent<br/>restaurant_agent.py]
    AG <-->|prompt + tool calls| LLM[(LLM via Groq<br/>openai/gpt-oss-120b)]
    KB[knowledge_base/<br/>restaurant_kb.md] -->|instructions| AG
    AG -->|tools| SV[RestaurantService<br/>services.py<br/>validation and rules]
    KB -->|menu, tables, hours| SV
    SV --> CSV[(data/orders.csv<br/>reservations.csv<br/>complaints.csv)]
    ADM[Admin dashboard tab] --> CSV
```

**Why this design:** the language model only talks and chooses tools. All rules (valid email, quantity
1–20, menu items exist, no past dates, opening hours, 90-minute slots, no overlapping bookings,
email must match to see an order) are plain Python in `agent/services.py`. So the rules hold even if
the model makes a mistake, and they are tested without any API key.

| Tool | What it does |
|---|---|
| `prepare_order` | Validates the order and calculates subtotal + delivery fee = total. Saves nothing. |
| `confirm_order` | Saves the prepared order after the customer says yes → `ORD-xxxx` |
| `check_order_status`, `cancel_order` | Need Order ID **and** the email used for it |
| `check_table_availability`, `book_table` | Smallest free table for 90 minutes → `RES-xxxx`, or suggested times |
| `get_reservation`, `cancel_reservation` | Need Reservation ID **and** email |
| `verify_order`, `file_complaint` | Checks the order exists, then records the complaint → `CMP-xxxx` |

## Project structure

```
app.py                         Streamlit UI (Chat tab + Admin dashboard tab)
agent/restaurant_agent.py      Pydantic AI agent, instructions and tools
agent/services.py              Business rules and validation
agent/knowledge.py             Reads menu / tables / hours / areas from the knowledge base
agent/store.py                 CSV storage with unique IDs
knowledge_base/restaurant_kb.md  The knowledge base document
data/*.csv                     orders, reservations, complaints (made-up sample data)
tests/test_services.py         Rule tests (no API key needed)
tests/test_agent_tools.py      Agent + tool wiring tests with a fake model
tests/run_live_cases.py        13 test-table conversations against the real model
docs/TEST_CASES.md             The test table
```

## Setup (Windows)

1. Install Python 3.11 or newer.
2. Open the project folder in VS Code and open a terminal (**Terminal → New Terminal**).
3. Create and activate a virtual environment:
   ```
   python -m venv venv
   venv\Scripts\activate
   ```
4. Install packages:
   ```
   pip install -r requirements.txt
   ```
5. Copy `.env.example` to `.env` and put your free Groq API key (from console.groq.com) in it:
   ```
   GROQ_API_KEY=gsk_...
   MODEL=groq:openai/gpt-oss-120b
   ADMIN_PASSWORD=choose_a_password
   ```
6. Run the app:
   ```
   streamlit run app.py
   ```

The API key is read from environment variables only. `.env` is in `.gitignore` and must never be uploaded.

## Tests

```
python -m pytest -q                 # 33 rule and tool tests, no API key needed
python -m tests.run_live_cases      # 13 conversations with the real model, writes docs/test_results.md
```

See [docs/TEST_CASES.md](docs/TEST_CASES.md) for the test table (double booking, wrong Order ID,
off-topic question and more).

## Deployment (Streamlit Community Cloud)

1. Push the repository to GitHub (without `.env`).
2. On share.streamlit.io: **Create app → Deploy a public app from GitHub**, main file `app.py`.
3. In **Advanced settings → Secrets** add:
   ```
   GROQ_API_KEY = "gsk_..."
   MODEL = "groq:openai/gpt-oss-120b"
   ADMIN_PASSWORD = "choose_a_password"
   ```
Note: on the free cloud, the CSV files reset when the app restarts.

## Screenshots

Add screenshots to `docs/screenshots/` and they will show here:

![Chat](docs/screenshots/chat.png)
![Admin dashboard](docs/screenshots/admin.png)

## Limitations

- CSV files are fine for a demo but not for many users at once; a real system would use a database.
- Email confirmation is not sent (no email server is configured).
- All customer data in `data/` is made up.
