"""Page tests: the real app.py runs against a fake agent and a fake Google sign-in, so no model, database, API key or internet is needed."""
import sys
import types
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")
SIGNED_IN = types.SimpleNamespace(is_logged_in = True, sub = "google-sub-1", name = "Ana Silva")
SIGNED_OUT = types.SimpleNamespace(is_logged_in = False)


@pytest.fixture
def broken_model():
    """A list the tests fill to make the fake agent fail, like the real model being down."""
    return []


@pytest.fixture
def marked_active():
    """The user ids app.py marked as active, so no database is needed."""
    return []

@pytest.fixture
def app(monkeypatch, broken_model, marked_active):
    class FakeAgent:
        def __init__(self, user_id, conversation_id):
            self.user_id = user_id
            self.conversation_id = conversation_id
            self.messages = []

        def handle(self, text, files=(), voice=None, on_message=None):
            if broken_model:
                raise RuntimeError("the model is down")
            text = text or (voice[0].decode() if voice else "")  # the fake recording is just its words
            on_message(text)
            return f"echo: {text}"

    # app.py does "from pathmaker.agent import Agent", so this replaces the real agent (and its API key check)
    fake_module = types.ModuleType("pathmaker.agent")
    fake_module.Agent = FakeAgent
    monkeypatch.setitem(sys.modules, "pathmaker.agent", fake_module)
    monkeypatch.setattr("pathmaker.store.list_conversations", lambda user_id: [])
    monkeypatch.setattr("pathmaker.store.mark_active", marked_active.append)
    monkeypatch.setattr(st, "user", SIGNED_IN)
    return AppTest.from_file(APP, default_timeout=10)


def test_signed_out_user_sees_banner_notice_and_google_button(app, monkeypatch):
    monkeypatch.setattr(st, "user", SIGNED_OUT)
    app.run()
    assert not app.exception
    assert any("AI assistant, not a person" in info.value for info in app.info)
    assert any("fictional data" in caption.value for caption in app.caption)
    assert any("30 days without activity" in caption.value for caption in app.caption)
    assert [button.label for button in app.button] == ["Sign in with Google"]
    assert len(app.chat_input) == 0  #no chat before signing in


def test_signed_in_user_gets_an_answer_under_their_google_id(app):
    app.run()
    app.chat_input[0].set_value("Hi").run()
    assert not app.exception
    assert [m.name for m in app.chat_message] == ["user", "assistant"]
    assert app.chat_message[1].markdown[0].value == "echo: Hi"
    assert app.session_state["chat"]["agent"].user_id == "google-sub-1"


def test_banner_notice_and_name_are_shown_when_signed_in(app):
    app.run()
    assert any("AI assistant, not a person" in info.value for info in app.info)
    assert any("fictional data" in caption.value for caption in app.caption)
    assert any("Ana Silva" in markdown.value for markdown in app.sidebar.markdown)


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
    assert [m.name for m in app.chat_message] == ["assistant"]  #only the welcome message is left
    assert "match you with companies" in app.chat_message[0].markdown[0].value


def test_opening_the_app_marks_the_user_active_only_once(app, marked_active):
    app.run()
    app.chat_input[0].set_value("Hi").run()
    assert marked_active == ["google-sub-1"]


def test_an_empty_chat_starts_with_a_welcome_message_and_examples(app):
    app.run()
    assert not app.exception
    assert [m.name for m in app.chat_message] == ["assistant"]
    welcome = app.chat_message[0].markdown[0].value
    assert "match you with companies" in welcome and "Which companies fit me?" in welcome


def test_the_welcome_message_goes_away_when_the_student_writes(app):
    app.run()
    app.chat_input[0].set_value("Hi").run()
    assert [m.name for m in app.chat_message] == ["user", "assistant"]
    assert "match you with companies" not in app.chat_message[1].markdown[0].value


def test_the_page_has_a_tagline_under_the_title(app):
    app.run()
    assert any("AI guide to the career fair" in caption.value for caption in app.caption)


def test_the_sign_in_page_says_what_the_assistant_does_and_keeps_the_30_day_notice(app, monkeypatch):
    monkeypatch.setattr(st, "user", SIGNED_OUT)
    app.run()
    assert any("Plans your visits" in markdown.value for markdown in app.markdown)
    assert any("30 days without activity" in caption.value for caption in app.caption)
    assert app.button[0].proto.type == "primary"


def test_the_sidebar_points_to_deleting_everything_in_the_chat(app):
    app.run()
    assert any("delete everything" in caption.value for caption in app.sidebar.caption)
    assert "Your data" in [subheader.value for subheader in app.sidebar.subheader]

def test_a_voice_message_shows_what_was_understood(app, monkeypatch):
    recording = types.SimpleNamespace(getvalue = lambda: b"I'm free from 10 to 12", type = "audio/wav", name = "voice.wav")
    monkeypatch.setattr(st, "chat_input", lambda *args, **kwargs: types.SimpleNamespace(text = "", files = [], audio = recording))
    app.run()
    assert not app.exception
    assert app.chat_message[-2].markdown[0].value == "I'm free from 10 to 12"
    assert app.chat_message[-1].markdown[0].value == "echo: I'm free from 10 to 12"
