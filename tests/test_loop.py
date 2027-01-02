"""Tests for the agent loop in llm.send: Gemini asks for a tool, the app runs it, and the result goes back until Gemini answers.
A fake chat plays Gemini, so no key or network is needed."""
import os

if not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = "test-key"  # the client is created when llm is imported, even though no test calls Google

import pytest
from google.genai import errors, types

from pathmaker import llm


def reply(*parts):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


def text(words):
    return reply(types.Part(text=words))


def asks(*calls):
    """A reply where Gemini asks for tools. Each call is (name, arguments)."""
    return reply(*[types.Part(function_call=types.FunctionCall(id=f"call-{i}", name=name, args=args))
                   for i, (name, args) in enumerate(calls)])


class FakeChat:
    """Plays Gemini: gives the prepared answers one by one, and remembers what the app sent."""

    def __init__(self, answers, tools=()):
        self.answers = list(answers)
        self.functions = {tool.__name__: tool for tool in tools}
        self.sent = []

    def send_message(self, content):
        self.sent.append(content)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def results_sent(chat, index):
    """The tool results the app sent in message number `index`, as (name, id, response)."""
    return [(p.function_response.name, p.function_response.id, p.function_response.response) for p in chat.sent[index]]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)


def test_an_answer_without_tools_comes_straight_back():
    chat = FakeChat([text("Hello")])
    assert llm.send(chat, "Hi").text == "Hello"
    assert chat.sent == ["Hi"]


def test_the_tool_gemini_asks_for_is_run_and_its_result_is_sent_back():
    def find_company(name: str) -> dict:
        return {"found": name}

    chat = FakeChat([asks(("find_company", {"name": "DataCorp"})), text("Visit DataCorp")], [find_company])
    assert llm.send(chat, "Which company?").text == "Visit DataCorp"
    assert results_sent(chat, 1) == [("find_company", "call-0", {"found": "DataCorp"})]


def test_every_tool_asked_for_in_one_turn_is_run_in_order():
    order = []

    def first() -> dict:
        order.append("first")
        return {"n": 1}

    def second() -> dict:
        order.append("second")
        return {"n": 2}

    chat = FakeChat([asks(("first", {}), ("second", {})), text("Done")], [first, second])
    llm.send(chat, "Go")
    assert order == ["first", "second"]
    assert [name for name, _, _ in results_sent(chat, 1)] == ["first", "second"]


def test_a_tool_that_fails_gives_gemini_an_error_and_the_chat_goes_on(capsys):
    def broken() -> dict:
        raise ValueError("Ana Example private text")

    chat = FakeChat([asks(("broken", {})), text("Sorry, I could not do that")], [broken])
    assert llm.send(chat, "Go").text == "Sorry, I could not do that"
    (_, _, response), = results_sent(chat, 1)
    assert "error" in response and "private" not in str(response)
    printed = capsys.readouterr().out
    assert "ValueError" in printed and "private" not in printed


def test_a_tool_name_that_does_not_exist_is_an_error_not_a_crash():
    chat = FakeChat([asks(("made_up_tool", {})), text("Sorry")])
    assert llm.send(chat, "Go").text == "Sorry"
    (_, _, response), = results_sent(chat, 1)
    assert "error" in response


def test_the_loop_stops_after_max_rounds_when_gemini_never_stops_asking():
    runs = []

    def again() -> dict:
        runs.append(1)
        return {}

    chat = FakeChat([asks(("again", {})) for _ in range(llm.MAX_ROUNDS + 5)], [again])
    llm.send(chat, "Go")
    assert len(chat.sent) == llm.MAX_ROUNDS
    assert len(runs) == llm.MAX_ROUNDS


def test_a_503_on_the_next_call_is_tried_again_without_running_the_tool_twice():
    runs = []

    def save() -> dict:
        runs.append(1)
        return {"saved": True}

    overloaded = errors.ServerError(503, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})
    chat = FakeChat([asks(("save", {})), overloaded, text("Saved")], [save])
    assert llm.send(chat, "Go").text == "Saved"
    assert len(runs) == 1  # the tool ran once, only the call to Gemini was repeated
    assert len(chat.sent) == 3


def test_an_error_that_is_not_a_503_is_not_tried_again():
    quota = errors.ClientError(400, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    chat = FakeChat([quota, text("never reached")])
    with pytest.raises(errors.ClientError):
        llm.send(chat, "Hi")
    assert len(chat.sent) == 1


@pytest.mark.parametrize("name, arguments, expected", [
    ("no_such_tool", {}, "add_visit"),
    ("add_visit", {}, "company"),
    ("add_visit", {"company": "DataCorp", "minutes": "many"}, "minutes")])
def test_a_wrong_call_tells_the_model_what_to_fix(name, arguments, expected):
    def add_visit(company: str, minutes: int = 20) -> dict:
        return {"added": company}

    call = types.FunctionCall(id="1", name=name, args=arguments)
    assert expected in llm._run_tool({"add_visit": add_visit}, call).function_response.response["error"]