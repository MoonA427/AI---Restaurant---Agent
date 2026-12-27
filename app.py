"""Streamlit UI for the Saffron House AI Restaurant Agent.  Run:  streamlit run app.py"""
import os

import pandas as pd
import streamlit as st

from agent import config
from agent.factory import make_service
from agent.restaurant_agent import ChatState, build_agent
from agent.services import ORDER_STATUSES
from agent.store import SCHEMAS

st.set_page_config(page_title="Saffron House - AI Restaurant Agent", page_icon="🍛", layout="wide")

# On Streamlit Cloud the keys are in st.secrets; copy them into environment variables for Pydantic AI.
try:
    for key, value in st.secrets.items():
        if isinstance(value, str):
            os.environ.setdefault(key, value)
except Exception:
    pass  # no secrets file when running locally with .env

KEY_FOR_PROVIDER = {"groq": "GROQ_API_KEY", "google-gla": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY",
                    "anthropic": "ANTHROPIC_API_KEY"}
MODEL = os.getenv("MODEL", config.MODEL)
EXAMPLES = ["What are your opening hours?", "Show me the BBQ menu",
            "I want to order 2 Chicken Biryani", "Book a table for 4 this Friday at 8 PM",
            "I have a complaint about my order", "Kya aap Clifton deliver karte hain?"]


@st.cache_resource
def get_agent():
    return build_agent(MODEL)


@st.cache_resource
def _service(kb_version: float):
    return make_service()


def get_service():
    # reload the knowledge base automatically when restaurant_kb.md is edited and saved
    return _service(config.KB_PATH.stat().st_mtime)


def new_chat():
    st.session_state.state = ChatState(service=get_service())
    st.session_state.history = []      # Pydantic AI messages, sent back to the model each turn
    st.session_state.chat = []         # (role, text) pairs shown on screen


if "state" not in st.session_state:
    new_chat()
state: ChatState = st.session_state.state
state.service = get_service()  # picks up knowledge base edits

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("🍛 Saffron House")
    kb = get_service().kb
    st.caption(" · ".join(x for x in (kb.address, kb.phone) if x))
    page = st.radio("Menu", ["💬 Chat", "📊 Admin dashboard"], label_visibility="collapsed")
    st.divider()
    st.subheader("Your IDs in this chat")
    if not (state.order_ids or state.reservation_ids or state.complaint_ids):
        st.write("Nothing yet.")
    for oid in state.order_ids:
        st.success(f"Order ID: **{oid}**")
    for rid in state.reservation_ids:
        st.info(f"Reservation ID: **{rid}**")
    for cid in state.complaint_ids:
        st.warning(f"Complaint ID: **{cid}**")
    if state.pending_order:
        st.write(f"⏳ Order waiting for your confirmation: **{state.pending_order['total']} PKR**")
    if st.button("🔄 New conversation", use_container_width=True):
        new_chat()
        st.rerun()
    st.caption(f"Model: `{MODEL}`")

# --------------------------------------------------------------------- chat
if page == "💬 Chat":
    st.title("Saffron House AI Assistant")
    st.caption("Ask about the menu, order food, book a table or report a problem. English or Roman Urdu.")

    if not st.session_state.chat:
        st.write("**Try:**")
        cols = st.columns(3)
        for i, example in enumerate(EXAMPLES):
            if cols[i % 3].button(example, key=f"ex{i}", use_container_width=True):
                st.session_state.queued = example
                st.rerun()

    for role, text in st.session_state.chat:
        with st.chat_message(role, avatar="🧑" if role == "user" else "🍛"):
            st.markdown(text)

    prompt = st.chat_input("Type your message...") or st.session_state.pop("queued", None)
    if prompt:
        st.session_state.chat.append(("user", prompt))
        with st.chat_message("user", avatar="🧑"):
            st.markdown(prompt)
        with st.chat_message("assistant", avatar="🍛"):
            provider = MODEL.split(":")[0]
            key_name = KEY_FOR_PROVIDER.get(provider)
            if key_name and not os.getenv(key_name):
                reply = f"⚠️ `{key_name}` is not set. Add it to your `.env` file (or Streamlit secrets) and restart."
            else:
                try:
                    with st.spinner("Thinking..."):
                        result = get_agent().run_sync(prompt, deps=state,
                                                      message_history=st.session_state.history)
                    st.session_state.history = result.all_messages()
                    reply = result.output
                except Exception as e:  # show a friendly message instead of a crash
                    reply = f"⚠️ Sorry, something went wrong: `{type(e).__name__}: {str(e)[:300]}`"
            st.markdown(reply)
        st.session_state.chat.append(("assistant", reply))
        st.rerun()  # refresh the sidebar so new IDs appear

# -------------------------------------------------------------------- admin
else:
    st.title("Admin dashboard")
    admin_password = os.getenv("ADMIN_PASSWORD", config.ADMIN_PASSWORD)
    if not admin_password:
        st.info("The dashboard is locked. Set `ADMIN_PASSWORD` in `.env` or Streamlit secrets to open it.")
    elif st.text_input("Admin password", type="password") != admin_password:
        st.caption("Enter the admin password to see orders, reservations and complaints.")
    else:
        store = get_service().store
        orders, reservations, complaints = (pd.DataFrame(store.read(n), columns=SCHEMAS[n])
                                            for n in ("orders", "reservations", "complaints"))
        active = orders[orders["status"] != "cancelled"]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Orders", len(orders))
        c2.metric("Revenue (PKR)", f"{pd.to_numeric(active['total']).sum():,.0f}")
        c3.metric("Reservations", len(reservations))
        c4.metric("Open complaints", int((complaints["status"] == "open").sum()))

        for title, name, df in (("Orders", "orders", orders), ("Reservations", "reservations", reservations),
                                ("Complaints", "complaints", complaints)):
            st.subheader(title)
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.download_button(f"Download {name}.csv", store.path(name).read_bytes(), f"{name}.csv",
                               "text/csv", key=f"dl_{name}")

        st.subheader("Update status")
        u1, u2 = st.columns(2)
        with u1:
            if len(orders):
                oid = st.selectbox("Order", orders["order_id"])
                status = st.selectbox("New order status", ORDER_STATUSES)
                if st.button("Update order"):
                    store.update("orders", oid, {"status": status})
                    st.rerun()
        with u2:
            if len(complaints):
                cid = st.selectbox("Complaint", complaints["complaint_id"])
                cstatus = st.selectbox("New complaint status", ["open", "in review", "resolved"])
                if st.button("Update complaint"):
                    store.update("complaints", cid, {"status": cstatus})
                    st.rerun()
