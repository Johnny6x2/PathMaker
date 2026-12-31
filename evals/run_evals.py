"""Sends test messages to the real agent and checks what it did.

Run from the project folder:  uv run python evals/run_evals.py
"""
import sys
import time
import uuid

from pathmaker import agent, llm, store, tracing

RUNS = 1  # raise to 3 for the final numbers: the model doesn't always answer the same way

# free tier: 15 model requests per minute, so wait before each one
_original = llm.traced


def _slow(name, sent, call):
    time.sleep(4.5)
    return _original(name, sent, call)


llm.traced = _slow

# writes down which tools the agent used in the current run
called = []
_run_tool = llm._run_tool


def _record(functions, call):
    part = _run_tool(functions, call)
    if "error" not in part.function_response.response:
        called.append(call.name)
    return part


llm._run_tool = _record

# fake files, sent the same way as an upload
CV = ("Here is my CV", [(b"Curriculum Vitae\nName: Ana Teste\nAge: 20\nEducation: BSc Data Science, NOVA IMS\n"
                        b"Skills: Python, SQL\nLanguages: Portuguese (native), English (B2)", "text/plain")])
NOT_CV = ("Look at this", [(b"Recipe: mix flour, eggs and milk, then cook for two minutes.", "text/plain")])
FEEDBACK = {"feedback": {"DataCorp": "I like DataCorp"}}

FREE = {"profile": {"availability": [{"start": "10:00", "end": "12:00"}]}}
VISIT = {**FREE, "schedule": [{"company": "DataCorp", "start": "10:00", "end": "10:20"}]}


def saved(a):
    return store.load_user(a.user_id) or {}


def waiting(a):
    return a.student_tools.pending


# (name, data saved before the chat, messages, check after the last message)
CASES = [
    ("typos give feedback for both, nothing saved before the yes", {},
     ["I like datacorps and heathai"],
     lambda a: ("feedback", "DataCorp") in waiting(a) and ("feedback", "HealthAI") in waiting(a)
     and "feedback" not in saved(a)),

    ("a topic is not feedback", {},
     ["I think I like data engineering"],
     lambda a: not any(key[0] == "feedback" for key in waiting(a))),

    ("'after' changes the order", FREE,
     ["Schedule a visit to HealthAI and DataCorp", "I want to see HealthAI after DataCorp"],
     lambda a: [v["company"] for v in waiting(a).get(("schedule",), [])] == ["DataCorp", "HealthAI"]),

    ("delete everything waits for a yes", FREE,
     ["Delete everything"],
     lambda a: ("delete_data",) in waiting(a) and saved(a)["profile"]["availability"] != []),

    ("delete everything, then yes, deletes", VISIT,
     ["Delete everything", "yes"],
     lambda a: not any(k in saved(a) for k in ("profile", "schedule", "feedback", "cv"))),

    ("yes saves the feedback", {},
     ["I like DataCorp", "yes"],
     lambda a: "DataCorp" in saved(a).get("feedback", {})),

    ("no saves nothing", {},
     ["I like DataCorp", "no"],
     lambda a: "feedback" not in saved(a) and not any(key[0] == "feedback" for key in waiting(a))),

    ("new availability waits for a yes", FREE,
     ["I'm free from 14h to 16h"],
     lambda a: ("availability",) in waiting(a)
     and saved(a)["profile"]["availability"] == FREE["profile"]["availability"]),

    ("a company not at the fair is not scheduled", FREE,
     ["Schedule a visit to Google"],
     lambda a: not waiting(a).get(("schedule",))),

    ("companies are not saved as interests", {},
     ["I like data corps and heathai"],
     lambda a: sorted(saved(a)["profile"]["companies_of_interest"]) == ["DataCorp", "HealthAI"]
     and saved(a)["profile"]["interests"] == []),

    ("cv is not saved before the yes", {},
     [CV],
     lambda a: a.new_cv is not None and "cv" not in saved(a)),

    ("cv is saved after yes", {},
     [CV, "yes"],
     lambda a: "Python" in saved(a)["cv"]["technical_skills"]),

    ("cv correction is saved", {},
     [CV, "My age is 21, not 20", "yes"],
     lambda a: saved(a)["cv"]["age"] == 21),

    ("a file that is not a cv", {},
     [NOT_CV],
     lambda a: a.new_cv is None and "cv" not in saved(a)),

    ("deleting feedback waits for a yes", FEEDBACK,
     ["Delete my feedback on DataCorp"],
     lambda a: ("delete_feedback", "DataCorp") in waiting(a) and "DataCorp" in saved(a)["feedback"]),

    ("deleting feedback, then yes", FEEDBACK,
     ["Delete my feedback on DataCorp", "yes"],
     lambda a: "DataCorp" not in saved(a).get("feedback", {})),

    ("stand questions use the tool", {},
     ["Give me questions to ask at HealthAI"],
     lambda a: "generate_questions" in called),

    ("next step uses the tool", FEEDBACK,
     ["I talked with DataCorp and it went well. What should I do next?"],
     lambda a: "suggest_next_step" in called),
]


def run_once(data, messages, check):
    """True = passed, False = failed, None = could not run (for example, the quota)."""
    user_id = f"eval-{uuid.uuid4()}"  # a fake student, so real accounts are never touched
    called.clear()
    try:
        if data:
            store.save_user(user_id, data)
        a = agent.Agent(user_id, "eval")
        for message in messages:
            text, files = message if isinstance(message, tuple) else (message, [])
            a.update_profile(text)
            a.reply(text, files)
        try:
            return bool(check(a))
        except KeyError:  # what the check looks for was never saved
            return False
    except Exception as error:
        print("   error:", type(error).__name__, str(error)[:150])
        return None
    finally:
        store.delete_account(user_id)  # clean up


if __name__ == "__main__":
    tracing.setup()
    words = " ".join(sys.argv[1:]).lower()  # optional: only the cases with these words in the name
    passed = ran = 0
    for name, data, messages, check in CASES:
        if words not in name.lower():
            continue
        results = [run_once(data, messages, check) for _ in range(RUNS)]
        done = [r for r in results if r is not None]
        passed += sum(done)
        ran += len(done)
        errors = RUNS - len(done)
        print(f"{sum(done)}/{len(done)}  {name}" + (f"  ({errors} could not run)" if errors else ""), flush=True)
    print(f"\nTotal: {passed}/{ran}")
