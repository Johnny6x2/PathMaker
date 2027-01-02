"""The model sometimes answers 503 (overloaded). These tests use a fake client, so no key, network or database is needed."""
import os

if not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = "test-key"  # the client is created when llm is imported, even though the tests never call Google

import pytest
from google.genai import errors

from pathmaker import config, llm


def overloaded():
    return errors.ServerError(503, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})


def quota_used_up():
    return errors.ClientError(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})


class Flaky:
    """Fails with the given errors one by one, then answers."""

    def __init__(self, failures):
        self.failures = list(failures)
        self.calls = 0

    def answer(self, *args, **kwargs):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return type("Response", (), {"text": "ok", "parsed": None})()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)


@pytest.fixture
def model(monkeypatch):
    """Installs a fake model client that fails as the test asks."""
    def install(failures):
        flaky = Flaky(failures)
        monkeypatch.setattr(llm, "client", type("Client", (), {"models": type("Models", (), {"generate_content": flaky.answer})()})())
        return flaky
    return install


def test_ask_tries_again_after_a_503(model):
    flaky = model([overloaded(), overloaded()])
    assert llm.ask("hello") == "ok"
    assert flaky.calls == 3


def test_ask_gives_up_after_the_last_attempt(model):
    flaky = model([overloaded()] * config.MODEL_ATTEMPTS)
    with pytest.raises(errors.ServerError):
        llm.ask("hello")
    assert flaky.calls == config.MODEL_ATTEMPTS


def test_ask_tries_again_after_a_429(model):
    flaky = model([quota_used_up()])
    assert llm.ask("hello") == "ok"
    assert flaky.calls == 2


def test_other_errors_are_not_retried(model):
    flaky = model([errors.ClientError(400, {"error": {"message": "bad request"}})])
    with pytest.raises(errors.ClientError):
        llm.ask("hello")
    assert flaky.calls == 1


def test_chat_message_tries_again_after_a_503():
    flaky = Flaky([overloaded()])
    chat = type("Chat", (), {"send_message": flaky.answer})()
    assert llm.send(chat, "hello").text == "ok"
    assert flaky.calls == 2


def test_chat_message_gives_up_after_the_last_attempt():
    flaky = Flaky([overloaded()] * config.MODEL_ATTEMPTS)
    chat = type("Chat", (), {"send_message": flaky.answer})()
    with pytest.raises(errors.ServerError):
        llm.send(chat, "hello")
    assert flaky.calls == config.MODEL_ATTEMPTS

def test_a_used_up_limit_gives_up_after_the_last_attempt(model):
    flaky = model([quota_used_up()] * config.QUOTA_ATTEMPTS)
    with pytest.raises(errors.ClientError):
        llm.ask("hello")
    assert flaky.calls == config.QUOTA_ATTEMPTS