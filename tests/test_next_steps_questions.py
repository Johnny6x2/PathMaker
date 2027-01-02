"""Tests for the tools that save next steps and the questions (and answers) for each company, and for swap_visits.
A fake store keeps everything in a dict, so no key, network or database is needed.
Every change must wait for a yes: it is proposed in one message and saved only in the next one."""
import copy
import os

if not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = "test-key"  #client is created when llm is imported, even though no test calls Google

import pytest

from pathmaker import agent, config, schemas, store, tools

COMPANIES = [{"name": "DataCorp", "field": "Data Science", "roles": ["Data Analyst"], "keywords": ["python"]},
             {"name": "HealthAI", "field": "Health technology", "roles": ["ML Engineer"], "keywords": ["ai"]},]
HOUR = [{"start": "10:00", "end": "11:00"}]
TWO_VISITS = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}, {"company": "HealthAI", "start": "10:20", "end":"10:40"}]


def question(number, text, answer = None, asked = False):
    return {"id": number, "question": text, "answer": answer, "asked": asked}


@pytest.fixture
def world(monkeypatch):
    state = {"users": {"ana": {"profile": {"availability": HOUR, "interests": ["python"]}}}}
    monkeypatch.setattr(config, "VISIT_MINUTES", 20)
    monkeypatch.setattr(store, "load_companies", lambda: copy.deepcopy(COMPANIES))
    monkeypatch.setattr(store, "load_user", lambda user_id: copy.deepcopy(state["users"].get(user_id)))
    monkeypatch.setattr(store, "save_user", lambda user_id, data: state["users"].setdefault(user_id, {}).update(copy.deepcopy(data)))
    return state


@pytest.fixture
def ana(world):
    return tools.StudentTools("ana")


def saved(world, field):
    return world["users"]["ana"].get(field)


# ------------------------------------------------ questions ------------------------------------------------

def test_new_questions_are_only_proposed_until_the_yes(world, ana):
    result = ana.add_questions("DataCorp", ["Do you hire interns?", "Which tools do you use?"])
    assert [q["id"] for q in result["new"]] == [1, 2]
    assert ana.confirm_questions() == {"note": "There is no question change waiting."}  #same message: not a yes
    assert saved(world, "questions") is None
    ana.new_message()  #the student answers yes
    ana.message = "yes"
    assert ana.confirm_questions() == {"saved": ["DataCorp"]}
    assert [q["question"] for q in saved(world, "questions")["DataCorp"]] == ["Do you hire interns?", "Which tools do you use?"]


def test_questions_are_not_added_twice_unless_the_student_asks_for_more(world, ana):
    world["users"]["ana"]["questions"] = {"DataCorp": [question(1, "Do you hire interns?")]}
    result = ana.add_questions("DataCorp", ["Another one"])
    assert "nothing was added" in result["note"]
    assert "needs_confirmation" in ana.add_questions("DataCorp", ["Another one"], more = True)


def test_there_is_a_limit_of_twenty_questions_per_company(ana):
    result = ana.add_questions("DataCorp", [f"Question {n}" for n in range(21)])
    assert "limit is 20" in result["error"]


def test_a_company_that_does_not_exist_is_refused(ana):
    assert "not found" in ana.add_questions("NoSuchCompany", ["Hello?"])["error"]
    assert "not found" in ana.get_questions("NoSuchCompany")["error"]


def test_an_answer_marks_the_question_as_asked(world, ana):
    world["users"]["ana"]["questions"] = {"DataCorp": [question(1, "Do you hire interns?"), question(2, "Which tools?")]}
    result = ana.update_question("DataCorp", 1, answer="Yes, from March")
    assert result["new"][0]["answer"] == "Yes, from March" and result["new"][0]["asked"] is True
    assert result["new"][1]["answer"] is None
    assert saved(world, "questions")["DataCorp"][0]["answer"] is None  #nothing saved yet


def test_deleting_questions_renumbers_the_rest_and_needs_the_yes(world, ana):
    world["users"]["ana"]["questions"] = {"DataCorp": [question(1, "A?"), question(2, "B?"), question(3, "C?")]}
    ana.delete_questions("DataCorp", [2])
    ana.new_message()
    ana.message = "yes"
    ana.confirm_questions()
    assert [(q["id"], q["question"]) for q in saved(world, "questions")["DataCorp"]] == [(1, "A?"), (2, "C?")]


def test_deleting_a_question_that_does_not_exist_changes_nothing(world, ana):
    world["users"]["ana"]["questions"] = {"DataCorp": [question(1, "A?")]}
    assert "error" in ana.delete_questions("DataCorp", [7])
    assert ana.pending == {}


def test_changes_to_the_same_company_stack_before_the_yes(world, ana):
    ana.add_questions("DataCorp", ["First?"])
    ana.add_questions("DataCorp", ["Second?"], more = True)
    ana.new_message()
    ana.message = "yes"
    ana.confirm_questions()
    assert [q["question"] for q in saved(world, "questions")["DataCorp"]] == ["First?", "Second?"]


def test_saying_no_drops_the_proposed_questions(world, ana):
    ana.add_questions("DataCorp", ["First?"])
    ana.new_message()
    ana.message = "yes"
    ana.reject("questions")
    assert ana.confirm_questions() == {"note": "There is no question change waiting."}
    assert saved(world, "questions") is None


# ------------------------------------------------ next steps ------------------------------------------------

def test_next_steps_are_only_proposed_until_the_yes(world, ana):
    result = ana.add_next_steps(["Email DataCorp", "Update my CV"])
    assert [s["id"] for s in result["new"]] == [1, 2]
    assert ana.confirm_next_steps() == {"note": "There is no next steps change waiting."}
    assert saved(world, "next_steps") is None
    ana.new_message()
    ana.message = "yes"
    ana.confirm_next_steps()
    assert [s["text"] for s in saved(world, "next_steps")] == ["Email DataCorp", "Update my CV"]


def test_a_step_can_be_added_at_a_position(world, ana):
    world["users"]["ana"]["next_steps"] = [{"id": 1, "text": "Apply", "done": False}, {"id": 2, "text": "Follow up", "done":False}]
    result = ana.add_next_steps(["Update my CV"], position = 2)
    assert [s["text"] for s in result["new"]] == ["Apply", "Update my CV", "Follow up"]
    ana.new_message()  #the numbers follow the new order when the student sees the list
    ana.message = "yes"
    ana.confirm_next_steps()
    assert [(s["id"], s["text"]) for s in saved(world, "next_steps")] == [(1, "Apply"), (2, "Update my CV"), (3, "Follow up")]


def test_a_step_can_be_marked_as_done_and_the_order_can_change(world, ana):
    world["users"]["ana"]["next_steps"] = [{"id": 1, "text": "Apply", "done": False}, {"id": 2, "text": "Follow up", "done":False}]
    ana.update_next_step(1, status="done")
    result = ana.reorder_next_steps([2, 1])
    assert [(s["text"], s["done"]) for s in result["new"]] == [("Follow up", False), ("Apply", True)]


def test_reordering_needs_every_id_exactly_once(world, ana):
    world["users"]["ana"]["next_steps"] = [{"id": 1, "text": "Apply", "done": False}, {"id": 2, "text": "Follow up", "done":False}]
    assert "error" in ana.reorder_next_steps([1])
    assert "error" in ana.update_next_step(9, text="Nothing")
    assert "error" in ana.delete_next_steps([9])


def test_there_is_a_limit_of_twenty_next_steps(ana):
    assert "limit is 20" in ana.add_next_steps([f"Step {n}" for n in range(21)])["error"]


def test_new_suggestions_replace_old_ones_but_keep_done_steps_and_the_students_own(world, ana):
    world["users"]["ana"]["next_steps"] = [{"id": 1, "text": "Own step", "done": False},
                                           {"id": 2, "text": "Old suggestion", "done": False, "auto": True},
                                           {"id": 3, "text": "Done suggestion", "done": True, "auto": True},]
    result = ana.suggest_steps(["New suggestion", "own step"])
    assert [s["text"] for s in result["new"]] == ["Own step", "Done suggestion", "New suggestion"]  #no duplicate of "own step"


def test_saying_no_drops_the_proposed_steps(world, ana):
    ana.add_next_steps(["Email DataCorp"])
    ana.new_message()
    ana.message = "yes"
    ana.reject("steps")
    assert ana.confirm_next_steps()["note"].startswith("There is no")
    assert saved(world, "next_steps") is None


# ------------------------------------------------ swap_visits ------------------------------------------------

def test_swap_visits_exchanges_the_times(world):
    world["users"]["ana"]["schedule"] = TWO_VISITS
    result = tools.StudentTools("ana").swap_visits("DataCorp", "healthai")
    assert [(v["company"], v["start"]) for v in result["new"]] == [("HealthAI", "10:00"), ("DataCorp", "10:20")]
    assert saved(world, "schedule") == TWO_VISITS  #only proposed


def test_swap_visits_refuses_a_company_that_is_not_scheduled(world):
    world["users"]["ana"]["schedule"] = TWO_VISITS
    assert "error" in tools.StudentTools("ana").swap_visits("DataCorp", "NoSuchCompany")


# ------------------------------------------------ what the student sees and delete everything ------------------------------------------------

class FakeModel:
    def __init__(self, text):
        self.text = text

    def send(self, chat, content):
        return type("Response", (), {"text": self.text})()


@pytest.fixture
def the_agent(world, monkeypatch):
    monkeypatch.setattr(store, "load_conversation", lambda user_id, conversation_id: [])
    monkeypatch.setattr(store, "save_conversation", lambda user_id, conversation_id, messages: None)
    monkeypatch.setattr(agent.llm, "start_chat", lambda **kwargs: object())
    monkeypatch.setattr(agent.llm, "send", FakeModel("Okay.").send)
    return agent.Agent("ana", "chat-1")


def test_the_answer_shows_the_steps_and_questions_that_wait_for_a_yes(the_agent):
    the_agent.student_tools.add_next_steps(["Email DataCorp"])
    the_agent.student_tools.add_questions("DataCorp", ["Do you hire interns?"])
    answer = the_agent.reply("Add them")
    assert "Also waiting for your yes" in answer
    assert "1. Email DataCorp (to do)" in answer
    assert "Questions for DataCorp:" in answer and "1. Do you hire interns?" in answer


def test_a_claim_that_steps_or_questions_were_saved_is_not_shown_when_nothing_was_saved(the_agent, monkeypatch):
    monkeypatch.setattr(agent.llm, "send", FakeModel("Your next steps have been saved.").send)
    assert the_agent.reply("Save my next steps").startswith("Nothing has been saved yet")
    monkeypatch.setattr(agent.llm, "send", FakeModel("The questions have been added.").send)
    assert the_agent.reply("Add the questions").startswith("Nothing has been saved yet")


def test_delete_everything_lists_and_removes_the_steps_and_questions(world, the_agent, monkeypatch):
    world["users"]["ana"]["next_steps"] = [{"id": 1, "text": "Email DataCorp", "done": False}]
    world["users"]["ana"]["questions"] = {"DataCorp": [question(1, "Do you hire interns?")]}

    def send(chat, content):  # the model calls the tool while it answers, like in the real app
        the_agent.delete_my_data()
        return FakeModel("Are you sure?").send(chat, content)

    monkeypatch.setattr(agent.llm, "send", send)
    answer = the_agent.reply("Delete everything")
    assert "Next step: Email DataCorp" in answer
    assert "Question for DataCorp: Do you hire interns? (answer: none)" in answer
    cleared = []
    monkeypatch.setattr(store, "clear_user", lambda user_id: cleared.append(user_id))
    the_agent.student_tools.new_message()
    the_agent.student_tools.message = "yes, delete all my data"
    assert the_agent.delete_my_data(confirmed=True)["deleted"] == "profile, CV, schedule, feedback, next steps and questions"
    assert cleared == ["ana"]


# ------------------------------------------------ the availability times ------------------------------------------------

def windows(*pairs):
    return [schemas.TimeWindow(start=start, end=end) for start, end in pairs]


def test_overlapping_and_touching_availability_windows_are_merged():
    merged = agent.merge_windows(windows(("9h", "12h"), ("11:30", "14"), ("14:00", "15:00"), ("18:00", "19:00")))
    assert [(w.start, w.end) for w in merged] == [("09:00", "15:00"), ("18:00", "19:00")]


def test_a_time_that_cannot_be_read_raises_so_the_old_availability_is_kept():
    with pytest.raises(ValueError):
        agent.merge_windows(windows(("morning", "12:00")))
