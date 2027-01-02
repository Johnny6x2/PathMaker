"""Tracing with Langfuse. This is the only file that imports the Langfuse SDK.

One user message = one trace. Inside it there is one box per model call and one per tool call.
"""
import contextlib

from langfuse import Langfuse, get_client, propagate_attributes

from pathmaker import config


def setup():
    """Runs when the app starts. Without keys, tracing is off and every function here does nothing."""
    Langfuse(
        public_key=config.LANGFUSE_PUBLIC_KEY or "none",
        secret_key=config.LANGFUSE_SECRET_KEY or "none",
        base_url=config.LANGFUSE_BASE_URL,
        environment=config.LANGFUSE_ENVIRONMENT,
        tracing_enabled=config.TRACING,
    )


def _content(value):
    """What people wrote is only recorded when TRACE_CONTENT is true."""
    return value if config.TRACE_CONTENT else None


def _mark_error(box, error):
    """Records only the type and code of an error, such as "ServerError 503". Its message can repeat what a student wrote."""
    box.update(level="ERROR", status_message=f"{type(error).__name__} {getattr(error, 'code', None) or ''}".strip())


@contextlib.contextmanager
def agent_turn(message, conversation_id):
    """The outer box: one message from the student, from start to answer."""
    failure = None
    with (
        get_client().start_as_current_observation(as_type="agent", name="pathmaker", input=_content(message)) as turn,
        propagate_attributes(session_id=conversation_id),  # says which conversation it belongs to
    ):
        try:
            yield turn
        except Exception as error:
            _mark_error(turn, error)
            turn.update(metadata={"outcome": "error"})
            failure = error
    if failure:
        raise failure  # only after the box is closed, or Langfuse would record the whole error message


def end_turn(turn, reply, outcome="answer"):
    """How the message ended. Anything but "answer" (round_cap or no_answer) is marked as an error."""
    failed = outcome != "answer"
    turn.update(output=_content(reply), metadata={"outcome": outcome},
                level="ERROR" if failed else None, status_message=outcome if failed else None)

@contextlib.contextmanager
def model_call(name, model, sent):
    """One request to Gemini."""
    failure = None
    with get_client().start_as_current_observation(as_type="generation", name=name, model=model, input=_content(sent)) as box:
        try:
            yield box
        except Exception as error:
            _mark_error(box, error)
            failure = error
    if failure:
        raise failure  # only after the box is closed, or Langfuse would record the whole error message


def model_result(box, response):
    """Writes down how many tokens the request used, and the answer if content is on."""
    usage = getattr(response, "usage_metadata", None)
    tokens = {}
    if usage:
        cached = getattr(usage, "cached_content_token_count", None) or 0  # cheaper, so Langfuse prices it apart
        tokens = {
            "input": (usage.prompt_token_count or 0) - cached + (usage.tool_use_prompt_token_count or 0),
            "input_cached_tokens": cached,
            "output": (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
        }
    calls = [call.name for call in getattr(response, "function_calls", None) or []]
    box.update(usage_details=tokens, output=_content(f"calls tools: {calls}" if calls else response.text))


def tool_call(name, arguments):
    """One tool that the agent decided to use."""
    return get_client().start_as_current_observation(as_type="tool", name=name, input=_content(arguments))


def tool_result(box, result):
    """A tool that answers with an "error" failed, even though the app kept working."""
    failed = "error" in result
    box.update(
        output=_content(result),
        level="ERROR" if failed else None,
        status_message="tool returned an error" if failed else None,
    )