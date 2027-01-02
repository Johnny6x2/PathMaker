"""Tests for what a yes or a no does when something else happens at the same time: several changes in one message,
an error while the student confirms, or a new availability together with a proposed schedule.
A fake store and a fake model are used, so no key, network or database is needed."""
import copy
import os
from datetime import date

if not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = "test-key"  # the client is created when llm is imported, even though no test calls Google

import pytest

from pathmaker import agent, config, schemas, store

COMPANIES = [{"name": name, "field": "Data Science", "roles": [], "keywords": []} for name in ("DataCorp", "HealthAI")]
VISIT = {"company": "DataCorp", "start": "10:00", "end": "10:20"}


@pytest.fixture
def db(monkeypatch):
    """What is stored for the only student."""
    data = {"profile": {"availability": [{"start": "10:00", "end": "11:00"}]}}
    monkeypatch.setattr(config, "VISIT_MINUTES", 20)
    monkeypatch.setattr(store, "load_companies", lambda: copy.deepcopy(COMPANIES))
    monkeypatch.setattr(store, "load_user", lambda user_id: copy.deepcopy(data))
    monkeypatch.setattr(store, "save_user", lambda user_id, new: data.update(copy.deepcopy(new)))
    monkeypatch.setattr(store, "load_conversation", lambda user_id, conversation_id: [])
    monkeypatch.setattr(store, "save_conversation", lambda user_id, conversation_id, messages: None)
    monkeypatch.setattr(agent.llm, "start_chat", lambda **kwargs: object())
    return data


@pytest.fixture
def ana(db):
    return agent.Agent("ana", "chat-1")


@pytest.fixture
def says(ana, monkeypatch):
    """says(message, action) sends a message. action = what the model does with the tools before it answers "Okay."."""
    def send_message(message, action=lambda tools: None):
        def send(chat, content):
            action(ana.student_tools)
            return type("Response", (), {"text": "Okay."})()

        monkeypatch.setattr(agent.llm, "send", send)
        return ana.reply(message)

    return send_message


def model_is_down(tools):
    raise RuntimeError("503")


def steps(*texts):
    return [{"id": number, "text": text, "done": False} for number, text in enumerate(texts, 1)]


def questions(*texts):
    return {"DataCorp": [{"id": number, "question": text, "answer": None, "asked": False} for number, text in enumerate(texts, 1)]}


def texts(items):
    return [item.get("text") or item.get("question") for item in items]


# ------------------------------------------------ the numbers ------------------------------------------------

def test_two_deletions_in_one_message_delete_the_items_the_student_saw(db, says):
    db.update(next_steps=steps("A", "B", "C", "D"), questions=questions("A", "B", "C", "D"))

    def delete_2_and_3(tools):
        for number in (2, 3):
            tools.delete_next_steps([number])
            tools.delete_questions("DataCorp", [number])

    answer = says("Delete 2 and 3", delete_2_and_3)
    assert "1. A (to do)" in answer and "2. D (to do)" in answer  # shown with the new numbers
    says("yes", lambda tools: (tools.confirm_next_steps(), tools.confirm_questions()))
    assert [(s["id"], s["text"]) for s in db["next_steps"]] == [(1, "A"), (2, "D")]
    assert texts(db["questions"]["DataCorp"]) == ["A", "D"]


def test_deleting_one_step_and_marking_another_uses_the_numbers_the_student_saw(db, says):
    db["next_steps"] = steps("A", "B", "C")
    says("Delete 1 and mark 2 as done", lambda tools: (tools.delete_next_steps([1]), tools.update_next_step(2, status="done")))
    says("yes", lambda tools: tools.confirm_next_steps())
    assert [(s["text"], s["done"]) for s in db["next_steps"]] == [("B", True), ("C", False)]


def test_an_item_can_be_added_before_a_number_after_another_was_deleted(db, says):
    db["next_steps"] = steps("A", "B", "C")
    says("Delete 1 and add X before 3", lambda tools: (tools.delete_next_steps([1]), tools.add_next_steps(["X"], position=3)))
    says("yes", lambda tools: tools.confirm_next_steps())
    assert texts(db["next_steps"]) == ["B", "X", "C"]


# ------------------------------------------------ "yes, and also..." ------------------------------------------------

def test_yes_and_also_add_another_keeps_the_new_one_waiting(db, says):
    says("Add A", lambda tools: (tools.add_next_steps(["A"]), tools.add_questions("DataCorp", ["A"])))
    answer = says("yes, and also X", lambda tools: (tools.add_next_steps(["X"]), tools.confirm_next_steps(),
                                                   tools.add_questions("DataCorp", ["X"], more=True), tools.confirm_questions()))
    assert texts(db["next_steps"]) == ["A"] and texts(db["questions"]["DataCorp"]) == ["A"]  # only what was accepted
    assert "2. X (to do)" in answer and "2. X" in answer.split("Questions for DataCorp")[1]
    says("yes", lambda tools: (tools.confirm_next_steps(), tools.confirm_questions()))
    assert texts(db["next_steps"]) == ["A", "X"] and texts(db["questions"]["DataCorp"]) == ["A", "X"]


def test_yes_and_also_another_visit_keeps_the_new_visit_waiting(db, says):
    says("Add DataCorp", lambda tools: tools.add_to_schedule("DataCorp"))
    answer = says("yes, and HealthAI too", lambda tools: (tools.add_to_schedule("HealthAI"), tools.confirm_schedule()))
    assert db["schedule"] == [VISIT]
    assert "Schedule: DataCorp 10:00–10:20, HealthAI 10:20–10:40" in answer


def test_a_deletion_repeated_after_the_yes_does_not_delete_other_items(db, says):
    """What Gemini really does after "yes, and also add X": it repeats the deletion of the message before."""
    db.update(next_steps=steps("A", "B", "C", "D"), questions=questions("A", "B", "C", "D"))
    says("Delete 2 and 3", lambda tools: (tools.delete_next_steps([2, 3]), tools.delete_questions("DataCorp", [2, 3])))
    says("yes, and also add X", lambda tools: (tools.confirm_next_steps(), tools.delete_next_steps([2, 3]), tools.add_next_steps(["X"]),
                                               tools.confirm_questions(), tools.delete_questions("DataCorp", [2, 3])))
    says("yes", lambda tools: tools.confirm_next_steps())
    assert texts(db["next_steps"]) == ["A", "D", "X"] and texts(db["questions"]["DataCorp"]) == ["A", "D"]


def test_the_same_number_can_be_deleted_again_if_the_student_asks(db, says):
    db["next_steps"] = steps("A", "B", "C")
    says("Delete 2", lambda tools: tools.delete_next_steps([2]))
    says("yes, and delete the new 2 too", lambda tools: (tools.confirm_next_steps(), tools.delete_next_steps([2])))
    says("yes", lambda tools: tools.confirm_next_steps())
    assert texts(db["next_steps"]) == ["A"]
    db["next_steps"] = steps("A", "B")
    says("Delete 2", lambda tools: tools.delete_next_steps([2]))  # a new request later needs nothing special
    says("yes", lambda tools: tools.confirm_next_steps())
    assert texts(db["next_steps"]) == ["A"]


def test_a_plain_yes_leaves_nothing_waiting(ana, says):
    says("Add A", lambda tools: tools.add_next_steps(["A"]))
    assert says("yes", lambda tools: tools.confirm_next_steps()) == "Okay."
    assert ana.student_tools.pending == {}


# ------------------------------------------------ no ------------------------------------------------

@pytest.mark.parametrize("kind", ["steps", "next_steps", "Steps"])
def test_no_drops_the_steps_even_if_the_model_uses_another_name(ana, says, kind):
    says("Add A", lambda tools: tools.add_next_steps(["A"]))
    says("no", lambda tools: tools.reject(kind))
    assert ana.student_tools.pending == {}


def test_reject_says_so_when_nothing_was_dropped(ana, says):
    says("Add DataCorp", lambda tools: tools.add_to_schedule("DataCorp"))
    ana.student_tools.new_message()
    assert "schedule" in ana.student_tools.reject("visits")["error"]  # tells the model what is waiting
    assert "remove_from_schedule" in ana.student_tools.reject("schedule", "DataCorp")["error"]
    assert ("schedule",) in ana.student_tools.asked


# ------------------------------------------------ done or not done ------------------------------------------------

@pytest.mark.parametrize("status, done", [("done", True), ("Done", True), ("completed", True), ("not done", False), ("To do", False)])
def test_the_status_of_a_step_can_be_written_in_different_ways(db, ana, status, done):
    db["next_steps"] = steps("A")
    assert ana.student_tools.update_next_step(1, status=status)["new"][0]["done"] is done


def test_a_status_that_is_not_clear_changes_nothing(db, ana):
    db.update(next_steps=steps("A"), questions=questions("A"))
    assert "error" in ana.student_tools.update_next_step(1, status="maybe")
    assert "error" in ana.student_tools.update_question("DataCorp", 1, status="maybe")
    assert ana.student_tools.pending == {}


# ------------------------------------------------ errors ------------------------------------------------

def test_after_an_error_the_student_can_say_yes_again(db, says):
    says("I like DataCorp", lambda tools: tools.save_feedback("DataCorp", "Great"))
    with pytest.raises(RuntimeError):
        says("yes", model_is_down)
    says("yes", lambda tools: tools.save_feedback("DataCorp", "Great", confirmed=True))
    assert db["feedback"] == {"DataCorp": "Great"}


def test_a_change_the_student_never_saw_cannot_be_accepted(db, ana, says, monkeypatch):
    monkeypatch.setattr(agent.llm, "ask", lambda *args, **kwargs: schemas.StudentProfile(availability=[schemas.TimeWindow(start="14:00", end="15:00")]))
    ana.update_profile("I am free from 14h to 15h")
    with pytest.raises(RuntimeError):
        says("I am free from 14h to 15h", lambda tools: (tools.add_next_steps(["A"]), model_is_down(tools)))
    says("yes", lambda tools: (ana.confirm_availability(), tools.confirm_next_steps()))
    assert db["profile"]["availability"] == [{"start": "10:00", "end": "11:00"}] and "next_steps" not in db


def test_an_answer_the_student_never_saw_is_not_remembered(ana, says, monkeypatch):
    says("Hello")
    works = store.save_conversation

    def database_down(user_id, conversation_id, messages):
        raise RuntimeError("database down")

    monkeypatch.setattr(store, "save_conversation", database_down)
    with pytest.raises(RuntimeError):
        says("Tell me about DataCorp")
    monkeypatch.setattr(store, "save_conversation", works)
    says("Tell me about HealthAI")
    assert [m["text"] for m in ana.messages if m["role"] == "user"] == ["Hello", "Tell me about HealthAI"]


def test_if_saving_fails_the_change_keeps_waiting(db, ana, says, monkeypatch):
    says("Add DataCorp", lambda tools: tools.add_to_schedule("DataCorp"))
    works = store.save_user

    def database_down(user_id, new):
        raise RuntimeError("database down")

    monkeypatch.setattr(store, "save_user", database_down)
    says("yes", lambda tools: tools.confirm_schedule())
    monkeypatch.setattr(store, "save_user", works)
    says("yes", lambda tools: tools.confirm_schedule())
    assert db["schedule"] == [VISIT]


# ------------------------------------------------ new availability and a proposed schedule ------------------------------------------------

def ask_both(ana, start, end):
    """The student was asked, in the same answer, about a new availability and about a visit at 10:00."""
    ana.student_tools.pending = {("availability",): [{"start": start, "end": end}], ("schedule",): [VISIT]}


@pytest.mark.parametrize("schedule_first", [False, True])
def test_yes_to_both_never_leaves_a_visit_outside_the_new_times(db, ana, says, schedule_first):
    ask_both(ana, "14:00", "15:00")
    actions = [lambda tools: ana.confirm_availability(), lambda tools: tools.confirm_schedule()]
    if schedule_first:
        actions.reverse()
    answer = says("yes", lambda tools: [action(tools) for action in actions])
    moved = [{"company": "DataCorp", "start": "14:00", "end": "14:20"}]
    if schedule_first:  # it was saved, and then moved with the availability
        assert db["schedule"] == moved
    else:  # the new time is shown and needs its own yes
        assert "schedule" not in db and "Schedule: DataCorp 14:00–14:20" in answer
        says("yes", lambda tools: tools.confirm_schedule())
        assert db["schedule"] == moved


def test_yes_to_both_saves_both_when_the_visit_still_fits(db, ana, says):
    ask_both(ana, "10:00", "12:00")
    says("yes", lambda tools: (ana.confirm_availability(), tools.confirm_schedule()))
    assert db["schedule"] == [VISIT] and db["profile"]["availability"] == [{"start": "10:00", "end": "12:00"}]


def test_a_proposed_visit_with_no_room_left_is_not_saved(db, ana, says):
    ask_both(ana, "14:00", "14:10")
    says("yes", lambda tools: (ana.confirm_availability(), tools.confirm_schedule()))
    assert db.get("schedule", []) == [] and ana.student_tools.pending == {}

@pytest.mark.parametrize("answer, kept", [("no, keep it", True), ("correct my age", True), ("yes", False), ("Sim!", False)])
def test_only_a_clear_yes_deletes_even_if_the_model_confirms(says, db, answer, kept):
    db.update({"feedback": {"DataCorp": "Great"}, "schedule": [VISIT]})
    says("delete both", lambda t: (t.delete_feedback("DataCorp"), t.remove_from_schedule("DataCorp")))
    says(answer, lambda t: (t.delete_feedback("DataCorp", confirmed=True), t.confirm_schedule()))
    assert ("DataCorp" in db["feedback"]) == kept
    assert (db["schedule"] == [VISIT]) == kept

def test_the_model_is_told_todays_date(ana, says, monkeypatch):
    sent = {}
    monkeypatch.setattr(agent.llm, "start_chat", lambda **kwargs: sent.update(kwargs))
    says("When is the DataCorp Open Day?")
    today = f"{date.today():%Y-%m-%d}"
    assert today in sent["system"]
    assert today in ana.student_tools._context(COMPANIES[0])  # used for the questions and the next steps


@pytest.mark.parametrize("text, calls, outcome", [("Hi", None, "answer"), (None, None, "no_answer"), (None, ["get_schedule"], "round_cap")])
def test_the_agent_says_how_the_message_ended(ana, monkeypatch, text, calls, outcome):
    monkeypatch.setattr(agent.llm, "send", lambda chat, content: type("Response", (), {"text": text, "function_calls": calls})())
    ana.reply("Hello")
    assert ana.outcome == outcome


def test_every_call_that_reads_a_file_says_its_text_is_not_an_instruction(ana, monkeypatch):
    rules = []
    monkeypatch.setattr(agent.llm, "ask", lambda *args, system=None, **kwargs: rules.append(system))
    monkeypatch.setattr(store, "save_file", lambda *args: None)
    monkeypatch.setattr(store, "load_files", lambda *args: [{"data": b"x", "mime_type": "application/pdf"}])
    ana.save_file((b"x", "application/pdf"))
    ana.search_files("What does it say?")
    assert rules == [agent.prompts.FILE_RULE_PROMPT] * 2