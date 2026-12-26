"""Page tests: the real app.py runs against a fake agent, so no model, database or API key is needed."""
import sys
import types
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def broken_model():
    """A list the tests fill to make the fake agent fail, like the real model being down."""
    return []


@pytest.fixture
def app(monkeypatch, broken_model):
    class FakeAgent:
        def __init__(self, user_id, conversation_id):
            self.user_id = user_id
            self.conversation_id = conversation_id
            self.messages = []

        def reply(self, text):
            if broken_model:
                raise RuntimeError("the model is down")
            return f"echo: {text}"

        def move_to_user(self, user_id):
            self.user_id = user_id

    # app.py does "from pathmaker.agent import Agent", so this replaces the real agent (and its API key check)
    fake_module = types.ModuleType("pathmaker.agent")
    fake_module.Agent = FakeAgent
    monkeypatch.setitem(sys.modules, "pathmaker.agent", fake_module)
    return AppTest.from_file(APP, default_timeout=10)


def test_banner_and_notice_are_always_shown(app):
    app.run()
    assert not app.exception
    assert any("AI assistant, not a person" in info.value for info in app.info)
    assert any("fictional data" in caption.value for caption in app.caption)


def test_guest_gets_an_answer(app):
    app.run()
    app.chat_input[0].set_value("Hi").run()
    assert not app.exception
    assert [m.name for m in app.chat_message] == ["user", "assistant"]
    assert app.chat_message[1].markdown[0].value == "echo: Hi"


def test_agent_error_shows_a_friendly_message(app, broken_model):
    broken_model.append(True)
    app.run()
    app.chat_input[0].set_value("Hi").run()
    assert not app.exception  # the page does not crash
    assert "something went wrong" in app.chat_message[1].markdown[0].value


def test_new_conversation_clears_the_chat(app):
    app.run()
    app.chat_input[0].set_value("Hi").run()
    assert len(app.chat_message) == 2
    next(b for b in app.sidebar.button if b.label == "New conversation").click().run()
    assert len(app.chat_message) == 0


def test_wrong_password_shows_an_error(app, monkeypatch):
    monkeypatch.setattr("pathmaker.users.log_in", lambda username, password: None)
    app.run()
    app.sidebar.text_input[0].set_value("ana")
    app.sidebar.text_input[1].set_value("wrong password")
    next(b for b in app.sidebar.button if b.label == "Log in").click().run()
    assert any("Wrong username or password" in error.value for error in app.sidebar.error)
