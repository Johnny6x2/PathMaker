"""Tests for the tools Gemini can call. No key, network or database is needed: the store is a fake that keeps everything in a dict.

Companies and students here are made up."""
import copy

import pytest

from pathmaker import config, store, tools

COMPANIES = [
    {"name": "DataCorp", "field": "Data Science", "roles": ["Data Analyst"], "keywords": ["python", "machine learning"]},
    {"name": "HealthAI", "field": "Health technology", "roles": ["ML Engineer"], "keywords": ["ai", "health"]},
    {"name": "BuildCo", "field": "Civil engineering", "roles": ["Site engineer"], "keywords": ["construction"]},
]
ONE_HOUR = [{"start": "10:00", "end": "11:00"}]  # room for three visits of 20 minutes


class World:
    """The fake database: one dict of users."""

    def __init__(self):
        self.users = {}

    def add_student(self, availability=None, **saved):
        self.users["ana"] = {"profile": {"availability": availability or []}, **saved}
        return tools.StudentTools("ana")


@pytest.fixture
def world(monkeypatch):
    fake = World()
    monkeypatch.setattr(config, "VISIT_MINUTES", 20)
    monkeypatch.setattr(store, "load_companies", lambda: copy.deepcopy(COMPANIES))
    monkeypatch.setattr(store, "load_user", lambda user_id: copy.deepcopy(fake.users.get(user_id)))
    monkeypatch.setattr(store, "save_user", lambda user_id, data: fake.users.setdefault(user_id, {}).update(copy.deepcopy(data)))
    return fake


def names(visits):
    return [v["company"] for v in visits]


# ------------------------------------------------ companies ------------------------------------------------

def test_match_companies_puts_the_best_match_first(world):
    result = tools.match_companies("Data Science", ["python"])
    assert result["matches"][0]["name"] == "DataCorp"


def test_match_companies_ignores_the_degree_word(world):
    assert tools.match_companies("BSc in Data Science")["matches"][0]["name"] == "DataCorp"


def test_match_companies_with_no_match_asks_for_more(world):
    assert "error" in tools.match_companies("Astrophysics")


def test_company_tools_report_a_database_failure_instead_of_crashing(world, monkeypatch):
    def down():
        raise RuntimeError("no database")
    monkeypatch.setattr(store, "load_companies", down)
    assert "error" in tools.match_companies("Data Science")
    assert "error" in tools.get_company_info("DataCorp")
    assert "error" in tools.list_companies()


def test_get_company_info_ignores_capital_letters_and_knows_unknown_names(world):
    assert tools.get_company_info("datacorp")["name"] == "DataCorp"
    assert "not found" in tools.get_company_info("Nowhere Ltd")["error"]


def test_list_companies_lists_every_company(world):
    assert [c["name"] for c in tools.list_companies()["companies"]] == ["DataCorp", "HealthAI", "BuildCo"]


# ------------------------------------------------ schedule ------------------------------------------------

def test_a_new_schedule_is_only_proposed_until_the_student_says_yes(world):
    student = world.add_student(ONE_HOUR)
    result = student.build_schedule(["DataCorp", "HealthAI"])
    assert "needs_confirmation" in result
    assert [(v["company"], v["start"]) for v in result["new"]] == [("DataCorp", "10:00"), ("HealthAI", "10:20")]
    assert "schedule" not in world.users["ana"]  # nothing saved yet


def test_the_model_cannot_confirm_a_schedule_in_the_same_message(world):
    student = world.add_student(ONE_HOUR)
    student.build_schedule(["DataCorp"])
    assert "note" in student.confirm_schedule()
    assert "schedule" not in world.users["ana"]


def test_a_schedule_is_saved_after_the_next_message_confirms_it(world):
    student = world.add_student(ONE_HOUR)
    proposed = student.build_schedule(["DataCorp", "HealthAI"])["new"]
    student.new_message()  # the student answers yes
    student.message = "yes"   
    assert student.confirm_schedule() == {"saved_schedule": proposed}
    assert world.users["ana"]["schedule"] == proposed


def test_build_schedule_says_which_companies_did_not_fit(world):
    student = world.add_student([{"start": "10:00", "end": "10:30"}])  # one visit only
    result = student.build_schedule(["DataCorp", "HealthAI"])
    assert names(result["new"]) == ["DataCorp"]
    assert result["did_not_fit"] == ["HealthAI"]


def test_build_schedule_needs_availability_and_real_companies(world):
    assert "error" in world.add_student([]).build_schedule(["DataCorp"])
    student = world.add_student(ONE_HOUR)
    assert "not found" in student.build_schedule(["Nowhere Ltd"])["error"]
    assert student.pending == {}


def test_add_to_schedule_refuses_a_time_when_the_student_is_busy(world):
    student = world.add_student(ONE_HOUR)
    assert "not free" in student.add_to_schedule("DataCorp", start="15:00")["error"]


def test_add_to_schedule_asks_before_taking_a_taken_time(world):
    visits = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}]
    student = world.add_student(ONE_HOUR, schedule=visits)
    clash = student.add_to_schedule("HealthAI", start="10:00")
    assert "taken" in clash["error"] and names(clash["taken_by"]) == ["DataCorp"]
    swapped = student.add_to_schedule("HealthAI", start="10:00", replace=True)
    assert names(swapped["new"]) == ["HealthAI"]  # DataCorp lost its time, and still nothing is saved
    assert world.users["ana"]["schedule"] == visits


def test_add_to_schedule_uses_the_next_free_time(world):
    visits = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}]
    student = world.add_student(ONE_HOUR, schedule=visits)
    added = student.add_to_schedule("HealthAI")["new"]
    assert [(v["company"], v["start"]) for v in added] == [("DataCorp", "10:00"), ("HealthAI", "10:20")]


def test_remove_from_schedule_proposes_and_knows_missing_companies(world):
    visits = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}]
    student = world.add_student(ONE_HOUR, schedule=visits)
    assert "note" in student.remove_from_schedule("HealthAI")
    assert student.remove_from_schedule("datacorp")["new"] == []
    assert world.users["ana"]["schedule"] == visits  # not removed until the yes


def test_adjust_schedule_moves_visits_that_no_longer_fit(world):
    visits = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}]
    student = world.add_student([{"start": "14:00", "end": "15:00"}], schedule=visits)
    result = student.adjust_schedule()
    assert [(v["company"], v["start"]) for v in result["new"]] == [("DataCorp", "14:00")]
    assert world.users["ana"]["schedule"] == visits


def test_adjust_schedule_does_nothing_when_everything_fits(world):
    visits = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}]
    assert "note" in world.add_student(ONE_HOUR, schedule=visits).adjust_schedule()


# ------------------------------------------------ feedback ------------------------------------------------

def test_feedback_is_saved_only_after_the_student_says_yes(world):
    student = world.add_student()
    assert "waiting_for_yes" in student.save_feedback("DataCorp", "Great talk")
    # the model tries to confirm in the same message: not allowed
    assert "waiting_for_yes" in student.save_feedback("DataCorp", "Great talk", confirmed=True)
    assert "feedback" not in world.users["ana"]


def test_feedback_saves_the_text_the_student_accepted_not_a_new_one(world):
    student = world.add_student()
    student.save_feedback("DataCorp", "Great talk")
    student.new_message()  # the student answers yes
    student.message = "yes"   
    assert student.save_feedback("DataCorp", "Something the model made up", confirmed=True) == {"saved": "DataCorp"}
    assert world.users["ana"]["feedback"] == {"DataCorp": "Great talk"}


def test_a_confirmation_without_a_question_saves_nothing(world):
    student = world.add_student()
    assert "waiting_for_yes" in student.save_feedback("DataCorp", "Great talk", confirmed=True)
    assert "feedback" not in world.users["ana"]


def test_feedback_for_an_unknown_company_is_refused(world):
    assert "not found" in world.add_student().save_feedback("Nowhere Ltd", "Great")["error"]


def test_deleting_feedback_needs_a_yes_too(world):
    student = world.add_student(feedback={"DataCorp": "Great talk"})
    assert "needs_confirmation" in student.delete_feedback("DataCorp")
    assert "needs_confirmation" in student.delete_feedback("DataCorp", confirmed=True)  # same message
    assert world.users["ana"]["feedback"] == {"DataCorp": "Great talk"}
    student.new_message()
    student.message = "yes"  
    assert student.delete_feedback("DataCorp", confirmed=True) == {"deleted": "DataCorp"}
    assert world.users["ana"]["feedback"] == {}


def test_deleting_missing_feedback_is_a_note(world):
    assert "note" in world.add_student().delete_feedback("DataCorp")


def test_reject_drops_a_waiting_change(world):
    student = world.add_student()
    student.save_feedback("DataCorp", "Great talk")
    student.new_message()
    student.message = "yes"   
    student.reject("feedback")
    assert "waiting_for_yes" in student.save_feedback("DataCorp", "Great talk", confirmed=True)
    assert "feedback" not in world.users["ana"]


def test_get_feedback_shows_what_is_saved(world):
    assert world.add_student(feedback={"DataCorp": "Great talk"}).get_feedback() == {"feedback": {"DataCorp": "Great talk"}}


# ------------------------------------------------ the model, faked ------------------------------------------------

def test_generate_questions_sends_the_company_and_returns_the_questions(world, monkeypatch):
    asked = {}

    def fake_ask(text, system=None, schema=None, file=None):
        asked["text"] = text
        return type("Answer", (), {"model_dump": lambda self: {"questions": ["What does a data analyst do here?"]}})()

    monkeypatch.setattr(tools.llm, "ask", fake_ask)
    result = world.add_student().generate_questions("DataCorp")
    assert result == {"questions": ["What does a data analyst do here?"]}
    assert "DataCorp" in asked["text"]


def test_generate_questions_for_an_unknown_company_never_calls_the_model(world, monkeypatch):
    monkeypatch.setattr(tools.llm, "ask", lambda *args, **kwargs: pytest.fail("the model should not be called"))
    assert "not found" in world.add_student().generate_questions("Nowhere Ltd")["error"]


# ------------------------------------------------ failures ------------------------------------------------

def test_a_failing_tool_returns_an_error_and_never_prints_its_message(world, monkeypatch, capsys):
    def broken(user_id):
        raise ValueError("Ana Example private text")
    monkeypatch.setattr(store, "load_user", broken)
    assert "error" in tools.StudentTools("ana").get_schedule()
    printed = capsys.readouterr().out
    assert "ValueError" in printed
    assert "private" not in printed
