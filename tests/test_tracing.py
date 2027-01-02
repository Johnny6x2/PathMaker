"""Tracing tests: a fake Gemini answers, and the traces stay in memory instead of going to Langfuse."""
import pytest
from google.genai import types
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from pathmaker import config, llm, tracing

SECRET = "my name is Ana"

memory = InMemorySpanExporter()
client = Langfuse(public_key="pk-test", secret_key="sk-test", span_exporter=memory, tracer_provider=TracerProvider())


def answer(part):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=10, candidates_token_count=5))


class FakeChat:
    """Asks for one tool first, then answers."""

    def __init__(self, tool):
        self.functions = {"find_company": tool}
        call = types.FunctionCall(id="1", name="find_company", args={"name": SECRET})
        self.answers = [answer(types.Part(function_call=call)), answer(types.Part(text="Hello Ana"))]

    def send_message(self, parts):
        return self.answers.pop(0)


def broken_tool(name: str) -> dict:
    raise ValueError(SECRET)


def working_tool(name: str) -> dict:
    return {"found": name}


@pytest.fixture
def traces(monkeypatch):
    memory.clear()
    monkeypatch.setattr(tracing, "get_client", lambda: client)

    def run(tool):
        with tracing.agent_turn(SECRET, "chat-1") as turn:
            reply = llm.send(FakeChat(tool), SECRET).text
            tracing.end_turn(turn, reply)
        client.flush()
        return memory.get_finished_spans()

    return run


def test_one_message_is_one_trace_with_the_model_and_tool_calls_inside(traces):
    spans = traces(working_tool)
    assert sorted(span.name for span in spans) == ["chat", "chat", "find_company", "pathmaker"]
    assert len({span.context.trace_id for span in spans}) == 1
    assert all(span.attributes["session.id"] == "chat-1" for span in spans)


def test_what_people_wrote_is_not_recorded_by_default(traces, monkeypatch):
    monkeypatch.setattr(config, "TRACE_CONTENT", False)
    spans = traces(broken_tool)
    assert len(spans) == 4
    assert "Ana" not in "".join(span.to_json() for span in spans)


def test_what_people_wrote_is_recorded_when_turned_on(traces, monkeypatch):
    monkeypatch.setattr(config, "TRACE_CONTENT", True)
    spans = traces(working_tool)
    assert "Ana" in "".join(span.to_json() for span in spans)


def test_a_failed_tool_is_marked_as_an_error(traces):
    tool = next(span for span in traces(broken_tool) if span.name == "find_company")
    assert tool.attributes["langfuse.observation.level"] == "ERROR"

def test_an_error_message_never_reaches_the_trace(traces, monkeypatch):
    monkeypatch.setattr(config, "TRACE_CONTENT", False)
    with pytest.raises(ValueError), tracing.agent_turn(SECRET, "chat-1"), tracing.model_call("ask", "model", SECRET):
        raise ValueError(SECRET)
    client.flush()
    spans = memory.get_finished_spans()
    assert len(spans) == 2
    assert all(span.attributes["langfuse.observation.level"] == "ERROR" for span in spans)
    assert "Ana" not in "".join(span.to_json() for span in spans)


def test_a_message_that_hit_the_round_limit_is_marked_as_an_error(traces):
    with tracing.agent_turn(SECRET, "chat-1") as turn:
        tracing.end_turn(turn, "Sorry", "round_cap")
    client.flush()
    span = memory.get_finished_spans()[-1]
    assert span.attributes["langfuse.observation.level"] == "ERROR"
    assert "round_cap" in span.to_json()