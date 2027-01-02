"""A plain yes counts every time, even twice in a row. Repeating anything else is not a yes."""
import pytest

from pathmaker import agent, llm, store, tools

COMPANY = {"name": "DataCorp", "field": "Data Science", "roles": [], "keywords": []}


class Answer:
    text = "Done."
    function_calls = None


@pytest.fixture
def student(monkeypatch):
    monkeypatch.setattr(store, "load_user", lambda user_id: {})
    monkeypatch.setattr(store, "load_conversation", lambda *ids: [])
    monkeypatch.setattr(store, "save_conversation", lambda *data: None)
    monkeypatch.setattr(store, "load_companies", lambda: [COMPANY])
    monkeypatch.setattr(llm, "start_chat", lambda **settings: None)
    monkeypatch.setattr(llm, "send", lambda chat, content: Answer())
    return agent.Agent("student", "chat")


@pytest.mark.parametrize("words", ["yes", "Yes.", "Yes!", "yes please", "sure", "confirm", "Sim.", "yes, delete all my data."])
def test_the_same_yes_counts_twice_in_a_row(student, words):
    student.reply(words)
    student.reply(words)
    assert student.student_tools.said_yes()


@pytest.mark.parametrize("words", ["I like DataCorp", "ok schedule DataCorp", "yes, I like DataCorp"])
def test_repeating_a_request_is_not_a_yes(student, words):
    student.reply(words)
    student.reply(words)
    assert not student.student_tools.said_yes()


def test_an_unknown_company_says_which_tool_to_use(student):
    for result in (tools.get_company_info("Nope"), student.student_tools.build_schedule(["Nope"]),
                   student.student_tools.generate_questions("Nope")):
        assert "list_companies" in result["error"]