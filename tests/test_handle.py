"""Agent.handle: the order of the steps for one message. No model, database or key is needed."""
import pytest

from pathmaker import agent, prompts, store


@pytest.fixture
def student(monkeypatch):
    monkeypatch.setattr(store, "load_user", lambda user_id: None)
    monkeypatch.setattr(store, "load_conversation", lambda user_id, conversation_id: [])
    a = agent.Agent("user-1", "chat-1")
    a.seen = []
    monkeypatch.setattr(a, "transcribe", lambda voice: voice[0].decode())
    monkeypatch.setattr(a, "update_profile", lambda text: a.seen.append(("profile", text)))
    monkeypatch.setattr(a, "reply", lambda text, files=(): a.seen.append(("reply", text)) or f"echo: {text}")
    return a


def test_the_profile_is_updated_before_the_answer(student):
    assert student.handle("Hi") == "echo: Hi"
    assert student.seen == [("profile", "Hi"), ("reply", "Hi")]


def test_a_recording_is_handled_like_a_typed_message(student):
    shown = []
    assert student.handle("", voice=(b"I am free at 10", "audio/wav"), on_message=shown.append) == "echo: I am free at 10"
    assert shown == ["I am free at 10"]
    assert student.seen[0] == ("profile", "I am free at 10")


def test_a_silent_recording_calls_nothing_else(student):
    assert student.handle("", voice=(b"", "audio/wav")) == agent.NOTHING_HEARD
    assert student.seen == []


def test_files_without_text_get_a_default_message(student):
    student.handle("", files=[(b"x", "application/pdf")])
    assert student.seen[-1] == ("reply", prompts.FILES_ONLY_MESSAGE)


def test_a_failed_profile_update_does_not_lose_the_answer(student, monkeypatch):
    def broken(text):
        raise RuntimeError("503")
    monkeypatch.setattr(student, "update_profile", broken)
    assert student.handle("Hi") == "echo: Hi"