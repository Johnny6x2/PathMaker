"""Tests for the checks in Agent.reply. A fake model answers, and the store is a fake, so no key, network or database is needed."""
import os

if not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = "test-key"  # the client is created when llm is imported, even though no test calls Google

import pytest

from pathmaker import agent, schemas, store


class FakeModel:
    """Gives the prepared answers one by one and remembers what the agent sent."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.sent = []

    def send(self, chat, content):
        self.sent.append(content)
        return type("Response", (), {"text": self.answers.pop(0)})()


@pytest.fixture
def setup(monkeypatch):
    """Returns a function: setup(answers) gives a new agent whose model says `answers`. `saved` holds what was stored."""
    saved = {}

    def build(answers):
        model = FakeModel(answers)
        monkeypatch.setattr(store, "load_conversation", lambda user_id, conversation_id: [])
        monkeypatch.setattr(store, "load_user", lambda user_id: {})
        monkeypatch.setattr(store, "load_companies", lambda: [])  # update_profile checks company names against the fair's companies
        monkeypatch.setattr(store, "save_user", lambda user_id, data: None)
        monkeypatch.setattr(store, "save_conversation", lambda user_id, conversation_id, messages: saved.update(messages=list(messages)))
        monkeypatch.setattr(agent.llm, "start_chat", lambda **kwargs: object())
        monkeypatch.setattr(agent.llm, "send", model.send)
        return agent.Agent("ana", "chat-1"), model

    build.saved = saved
    return build


def test_a_normal_answer_is_returned_as_it_is_and_the_conversation_is_saved(setup):
    ana, model = setup(["DataCorp looks like a good fit."])
    assert ana.reply("Which company should I visit?") == "DataCorp looks like a good fit."
    assert len(model.sent) == 1
    assert [m["role"] for m in setup.saved["messages"]] == ["user", "model"]


def test_a_claim_that_something_was_saved_is_checked_and_asked_again(setup):
    ana, model = setup(["I've saved your feedback for DataCorp.", "Do you want me to save it? (yes/no)"])
    answer = ana.reply("I liked DataCorp")
    assert model.sent[1].startswith("SYSTEM CHECK")  # nothing was saved, so the model is told so
    assert answer == "Do you want me to save it? (yes/no)"


def test_a_claim_that_is_repeated_is_replaced_by_an_honest_answer(setup):
    ana, model = setup(["I've saved your feedback for DataCorp.", "Your feedback has been saved."])
    answer = ana.reply("I liked DataCorp")
    assert answer.startswith("Nothing has been saved yet")


def test_an_empty_answer_gets_a_polite_fallback(setup):
    ana, _ = setup([""])
    assert ana.reply("Hello").startswith("Sorry, I couldn't write an answer")


def test_a_pending_change_is_listed_under_the_answer(setup):
    ana, _ = setup(["Here is the plan."])
    ana.student_tools.pending[("delete_feedback", "DataCorp")] = True
    answer = ana.reply("Hello")
    assert "Also waiting for your yes" in answer and "DataCorp" in answer


def test_a_new_availability_waits_for_a_yes_and_the_old_one_is_kept(setup, monkeypatch):
    ana, _ = setup(["Sure."])
    new_profile = schemas.StudentProfile(availability=[schemas.TimeWindow(start="14:00", end="16:00")])
    monkeypatch.setattr(agent.llm, "ask", lambda *args, **kwargs: new_profile)
    ana.update_profile("I am free from 14h to 16h")
    assert ana.profile.availability == []  # not saved yet
    answer = ana.reply("I am free from 14h to 16h")
    assert "Should I save this change? (yes/no)" in answer
    assert ana.student_tools.pending[("availability",)] == [{"start": "14:00", "end": "16:00"}]

@pytest.mark.parametrize("start, end", [("25:00", "27:00"), ("10:00", "10:75"), ("16:00", "10:00")])
def test_impossible_times_are_refused(start, end):
    with pytest.raises(ValueError):
        agent.merge_windows([schemas.TimeWindow(start=start, end=end)])
