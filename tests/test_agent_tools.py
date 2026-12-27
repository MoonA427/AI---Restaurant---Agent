"""Checks that the Pydantic AI agent and its tools are wired correctly, using a scripted fake model
(FunctionModel), so no API key is needed."""
from datetime import datetime

from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from agent.factory import make_service
from agent.restaurant_agent import ChatState, build_agent

NOW = datetime(2027, 1, 12, 10, 0)


def scripted(*steps):
    """A fake model that makes the given tool calls in order, then replies with text."""
    calls = iter(steps)

    def model(messages, info):
        step = next(calls, None)
        if step is None:
            return ModelResponse(parts=[TextPart("done")])
        name, args = step
        return ModelResponse(parts=[ToolCallPart(name, args)])
    return FunctionModel(model)


def tool_results(result):
    return [p.content for m in result.all_messages() for p in m.parts if isinstance(p, ToolReturnPart)]


def test_order_flow_prepare_then_confirm(tmp_path):
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    agent = build_agent()
    order = {"name": "Ali", "email": "ali@example.com", "delivery_address": "House 1, Street 2",
             "delivery_area": "DHA", "items": [{"item": "Chicken Karahi (Half)", "quantity": 1}]}
    with agent.override(model=scripted(("prepare_order", order))):
        r1 = agent.run_sync("I want a half chicken karahi", deps=state)
    assert tool_results(r1)[0]["total"] == 1600 + 200
    assert state.service.store.read("orders") == []          # not saved before confirmation

    with agent.override(model=scripted(("confirm_order", {}))):
        r2 = agent.run_sync("yes confirm", deps=state, message_history=r1.all_messages())
    assert tool_results(r2)[-1]["order_id"] == "ORD-1001"
    assert state.order_ids == ["ORD-1001"] and state.pending_order is None


def test_confirm_without_prepare_saves_nothing(tmp_path):
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    agent = build_agent()
    with agent.override(model=scripted(("confirm_order", {}))):
        r = agent.run_sync("confirm", deps=state)
    assert tool_results(r)[0]["ok"] is False
    assert state.service.store.read("orders") == []


def test_booking_tool_records_reservation_id(tmp_path):
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    agent = build_agent()
    args = {"name": "Sara", "email": "sara@example.com", "date": "2027-01-15", "time": "20:00", "party_size": 4}
    with agent.override(model=scripted(("book_table", args))):
        agent.run_sync("book a table", deps=state)
    assert state.reservation_ids == ["RES-1001"]


def test_instructions_include_knowledge_base_and_date(tmp_path):
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    agent = build_agent()
    seen = {}

    def model(messages, info):
        seen["text"] = messages[-1].instructions
        return ModelResponse(parts=[TextPart("hi")])
    with agent.override(model=FunctionModel(model)):
        agent.run_sync("hello", deps=state)
    assert "Tuesday, 2027-01-12" in seen["text"] and "Chicken Biryani" in seen["text"]


def test_made_up_order_id_is_rejected_and_model_must_confirm(tmp_path):
    """If the model claims an order is placed with an invented ID, the reply is sent back and the
    model has to call confirm_order, so the real ID is saved and shown."""
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    agent = build_agent()
    order = {"name": "Ali", "email": "ali@example.com", "delivery_address": "House 1, Street 2",
             "delivery_area": "Clifton", "items": [{"item": "Chicken Tikka", "quantity": 2}]}
    with agent.override(model=scripted(("prepare_order", order))):
        r1 = agent.run_sync("2 chicken tikka", deps=state)

    replies = iter(["Your order is already confirmed. Order ID: ORD-2026-12-27-001", None,
                    "Done! Your Order ID is ORD-1001."])

    def model(messages, info):
        reply = next(replies)
        if reply is None:
            return ModelResponse(parts=[ToolCallPart("confirm_order", {})])
        return ModelResponse(parts=[TextPart(reply)])
    with agent.override(model=FunctionModel(model)):
        r2 = agent.run_sync("confirm", deps=state, message_history=r1.all_messages())
    assert r2.output == "Done! Your Order ID is ORD-1001."
    assert state.order_ids == ["ORD-1001"] and len(state.service.store.read("orders")) == 1


def test_ids_typed_by_customer_are_allowed(tmp_path):
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    agent = build_agent()
    with agent.override(model=FunctionModel(lambda m, i: ModelResponse(parts=[TextPart(
            "I could not find ORD-9999 for that email.")]))):
        assert "ORD-9999" in agent.run_sync("status of ORD-9999 please", deps=state).output


def test_non_ascii_hyphen_in_id_is_normalised(tmp_path):
    state = ChatState(service=make_service(tmp_path, now=lambda: NOW))
    state.order_ids.append("ORD-1001")
    agent = build_agent()
    with agent.override(model=FunctionModel(lambda m, i: ModelResponse(parts=[TextPart(
            "Your Order ID is ORD\u20111001.")]))):
        assert agent.run_sync("thanks", deps=state).output == "Your Order ID is ORD-1001."
