"""Tests for two tools that change what a student has saved: delete_my_data (the agent) and reorder_schedule (the schedule tools).
A fake store keeps everything in a dict, so no key, network or database is needed."""
import copy
import os

if not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = "test-key"  # the client is created when llm is imported, even though no test calls Google

import pytest

from pathmaker import agent, config, store, tools

COMPANIES = [
    {"name": "DataCorp", "field": "Data Science", "roles": ["Data Analyst"], "keywords": ["python"]},
    {"name": "HealthAI", "field": "Health technology", "roles": ["ML Engineer"], "keywords": ["ai"]},
    {"name": "BuildCo", "field": "Civil engineering", "roles": ["Site engineer"], "keywords": ["construction"]},
]
HOUR = [{"start": "10:00", "end": "11:00"}]
TWO_VISITS = [{"company": "DataCorp", "start": "10:00", "end": "10:20"}, {"company": "HealthAI", "start": "10:20", "end": "10:40"}]


class FakeModel:
    def __init__(self, answers):
        self.answers = list(answers)

    def send(self, chat, content):
        return type("Response", (), {"text": self.answers.pop(0)})()


@pytest.fixture
def world(monkeypatch):
    """A fake database with one student, Ana. world["users"] is what is stored, world["cleared"] lists the users whose data was cleared."""
    state = {"users": {}, "cleared": [], "patch": monkeypatch}

    def clear_user(user_id):
        state["cleared"].append(user_id)
        for field in ("profile", "cv", "schedule", "feedback", "next_steps", "questions"):
            state["users"].get(user_id, {}).pop(field, None)

    monkeypatch.setattr(config, "VISIT_MINUTES", 20)
    monkeypatch.setattr(store, "load_companies", lambda: copy.deepcopy(COMPANIES))
    monkeypatch.setattr(store, "load_user", lambda user_id: copy.deepcopy(state["users"].get(user_id)))
    monkeypatch.setattr(store, "save_user", lambda user_id, data: state["users"].setdefault(user_id, {}).update(copy.deepcopy(data)))
    monkeypatch.setattr(store, "clear_user", clear_user)
    monkeypatch.setattr(store, "load_conversation", lambda user_id, conversation_id: [])
    monkeypatch.setattr(store, "save_conversation", lambda user_id, conversation_id, messages: None)
    monkeypatch.setattr(agent.llm, "start_chat", lambda **kwargs: object())
    return state


def student(world, **saved):
    world["users"]["ana"] = {"profile": {"availability": HOUR, "interests": ["python"]}, **saved}
    return tools.StudentTools("ana")


def times(visits):
    return [(v["company"], v["start"], v["end"]) for v in visits]


# ------------------------------------------------ reorder_schedule ------------------------------------------------

def test_reorder_swaps_the_companies_and_keeps_the_times(world):
    ana = student(world, schedule=TWO_VISITS)
    result = ana.reorder_schedule(["HealthAI", "DataCorp"])
    assert times(result["new"]) == [("HealthAI", "10:00", "10:20"), ("DataCorp", "10:20", "10:40")]


def test_reorder_only_proposes_and_saves_nothing_before_the_yes(world):
    ana = student(world, schedule=TWO_VISITS)
    ana.reorder_schedule(["HealthAI", "DataCorp"])
    assert world["users"]["ana"]["schedule"] == TWO_VISITS
    ana.new_message()  # the student answers yes
    ana.message = "yes"
    ana.confirm_schedule()
    assert times(world["users"]["ana"]["schedule"])[0] == ("HealthAI", "10:00", "10:20")


def test_reorder_ignores_capital_letters(world):
    result = student(world, schedule=TWO_VISITS).reorder_schedule(["healthai", "DATACORP"])
    assert [v["company"] for v in result["new"]] == ["HealthAI", "DataCorp"]


def test_reorder_refuses_a_company_that_is_not_scheduled(world):
    result = student(world, schedule=TWO_VISITS).reorder_schedule(["BuildCo", "DataCorp"])
    assert "BuildCo" in result["error"] and "add_to_schedule" in result["error"]


def test_reorder_works_on_a_proposal_that_is_not_saved_yet(world):
    ana = student(world)
    ana.build_schedule(["DataCorp", "HealthAI"])  # proposed in this same message
    result = ana.reorder_schedule(["HealthAI", "DataCorp"])
    assert [v["company"] for v in result["new"]] == ["HealthAI", "DataCorp"]
    assert "schedule" not in world["users"]["ana"]


def test_reorder_keeps_the_visits_that_are_not_mentioned_in_place(world):
    three = TWO_VISITS + [{"company": "BuildCo", "start": "10:40", "end": "11:00"}]
    result = student(world, schedule=three).reorder_schedule(["HealthAI", "DataCorp"])
    assert times(result["new"]) == [("HealthAI", "10:00", "10:20"), ("DataCorp", "10:20", "10:40"), ("BuildCo", "10:40", "11:00")]


# ------------------------------------------------ reschedule (new availability) ------------------------------------------------

def test_reschedule_moves_a_visit_that_no_longer_fits_and_saves_nothing(world):
    ana = student(world, schedule=TWO_VISITS)
    new, affected = ana.reschedule([{"start": "14:00", "end": "15:00"}], TWO_VISITS)
    assert times(new) == [("DataCorp", "14:00", "14:20"), ("HealthAI", "14:20", "14:40")]
    assert len(affected) == 2
    assert world["users"]["ana"]["schedule"] == TWO_VISITS


def test_reschedule_removes_a_visit_when_there_is_no_free_time_left(world):
    new, affected = student(world, schedule=TWO_VISITS).reschedule([{"start": "14:00", "end": "14:20"}], TWO_VISITS)
    assert times(new) == [("DataCorp", "14:00", "14:20")]  # HealthAI has no room
    assert len(affected) == 2


def test_reschedule_leaves_visits_that_still_fit(world):
    new, affected = student(world, schedule=TWO_VISITS).reschedule(HOUR, TWO_VISITS)
    assert new == TWO_VISITS and affected == []


# ------------------------------------------------ delete_my_data ------------------------------------------------

def agent_for(world, answers=("Okay.",), **saved):
    student(world, **saved)
    world["patch"].setattr(agent.llm, "send", FakeModel(answers).send)
    return agent.Agent("ana", "chat-1")


def ask_to_delete(world, ana):
    """Ana writes "Delete everything" and the model calls the tool while it answers, like in the real app."""
    def send(chat, content):
        ana.delete_my_data()
        return type("Response", (), {"text": "Are you sure?"})()

    world["patch"].setattr(agent.llm, "send", send)
    return ana.reply("Delete everything")


def test_delete_my_data_asks_first_and_deletes_nothing(world):
    ana = agent_for(world)
    assert "needs_confirmation" in ana.delete_my_data()
    assert world["cleared"] == []


def test_the_model_cannot_confirm_the_deletion_in_the_same_message(world):
    ana = agent_for(world)
    ana.delete_my_data()
    assert "needs_confirmation" in ana.delete_my_data(confirmed=True)
    assert world["cleared"] == []


def test_a_confirmation_without_a_question_deletes_nothing(world):
    ana = agent_for(world)
    assert "needs_confirmation" in ana.delete_my_data(confirmed=True)
    assert world["cleared"] == []


def test_after_the_yes_only_this_students_data_is_cleared_and_the_agent_forgets_it(world):
    world["users"]["bob"] = {"profile": {"interests": ["sql"]}}
    ana = agent_for(world, schedule=TWO_VISITS, feedback={"DataCorp": "Great talk"})
    ana.delete_my_data()
    ana.student_tools.new_message()  # the student answers yes
    ana.student_tools.message = "yes, delete all my data"
    result = ana.delete_my_data(confirmed=True)
    assert result["deleted"].startswith("profile, CV, schedule")  # the list may grow, the start must not change
    assert world["cleared"] == ["ana"]
    assert world["users"]["bob"] == {"profile": {"interests": ["sql"]}}  # nobody else is touched
    assert ana.profile.interests == [] and ana.cv is None
    assert ana.student_tools.pending == {} and ana.student_tools.asked == {}


def test_saying_no_drops_the_deletion(world):
    ana = agent_for(world)
    ana.delete_my_data()
    ana.student_tools.new_message()
    ana.student_tools.reject("delete_data")
    assert "needs_confirmation" in ana.delete_my_data(confirmed=True)
    assert world["cleared"] == []


def test_an_unanswered_deletion_is_dropped_so_a_later_yes_deletes_nothing(world):
    ana = agent_for(world)
    assert "Delete all of this" in ask_to_delete(world, ana)
    world["patch"].setattr(agent.llm, "send", FakeModel(["HealthAI is at the fair."]).send)
    assert "Delete all of this" not in ana.reply("Tell me about HealthAI")  # not answered: no longer waiting
    ana.student_tools.new_message()  # a yes to something else
    assert "needs_confirmation" in ana.delete_my_data(confirmed=True)
    assert world["cleared"] == []


def test_a_yes_right_after_the_question_still_deletes(world):
    ana = agent_for(world)
    ask_to_delete(world, ana)

    def says_yes(chat, content):
        ana.delete_my_data(confirmed=True)
        return type("Response", (), {"text": "Done."})()

    world["patch"].setattr(agent.llm, "send", says_yes)
    ana.reply("yes, delete all my data")
    assert world["cleared"] == ["ana"]


@pytest.mark.parametrize("lie", ["I've deleted all your data.", "I have successfully deleted everything.", "I’ve erased all of your saved information.",
                                 "Your profile has been deleted.", "All your data is now deleted."])
def test_the_app_never_says_the_data_was_deleted_when_it_was_not(world, lie):
    ana = agent_for(world, [lie, lie])  # the model repeats it after the check
    answer = ana.reply("Delete everything")
    assert answer.startswith("Nothing has been deleted yet.") and "delete everything" in answer
    assert world["users"]["ana"]["profile"]["interests"] == ["python"]


def test_after_a_false_deletion_the_model_gets_a_second_chance(world):
    ana = agent_for(world, ["I've deleted all your data.", "I can delete it if you want."])
    assert ana.reply("Delete everything") == "I can delete it if you want."


def test_a_false_deletion_while_the_question_is_open_still_shows_the_question(world):
    ana = agent_for(world)

    def send(chat, content):
        ana.delete_my_data()
        return type("Response", (), {"text": "I've deleted all your data."})()

    world["patch"].setattr(agent.llm, "send", send)
    answer = ana.reply("Delete everything")
    assert answer.startswith("Nothing has been deleted yet.\n\nAlso waiting for your yes")


def test_a_true_deletion_can_be_said_now_and_in_later_messages(world):
    ana = agent_for(world)
    ask_to_delete(world, ana)

    def says_yes(chat, content):
        ana.delete_my_data(confirmed=True)
        return type("Response", (), {"text": "I've deleted all your data."})()

    world["patch"].setattr(agent.llm, "send", says_yes)
    assert ana.reply("yes, delete all my data") == "I've deleted all your data."
    world["patch"].setattr(agent.llm, "send", FakeModel(["Yes, your data has been deleted."]).send)
    assert ana.reply("Is it gone?") == "Yes, your data has been deleted."


@pytest.mark.parametrize("fine", ["I haven't deleted your data.", "Your data will be deleted if you say yes.", "Nothing has been deleted.",
                                  "I've removed Python from your profile.", "I've updated your profile.", "Do you want me to delete all your data?"])
def test_normal_sentences_about_the_data_are_left_alone(world, fine):
    assert agent_for(world, [fine]).reply("Hello") == fine


def test_other_unanswered_changes_keep_waiting(world):
    ana = agent_for(world, ["HealthAI is at the fair."])
    ana.student_tools.pending[("schedule",)] = TWO_VISITS
    assert "Schedule: DataCorp" in ana.reply("Tell me about HealthAI")
    assert ana.student_tools.pending[("schedule",)] == TWO_VISITS


def test_the_answer_lists_everything_that_would_be_deleted(world):
    ana = agent_for(world, schedule=TWO_VISITS[:1], feedback={"DataCorp": "Great   talk"})
    answer = ask_to_delete(world, ana)
    assert "Delete all of this" in answer
    assert "interests: python" in answer
    assert "Visit: DataCorp 10:00–10:20" in answer
    assert "Feedback on DataCorp: Great talk" in answer  # extra spaces are cleaned
    assert "past chats and uploaded files stay" in answer


def test_the_list_says_so_when_nothing_is_saved(world):
    ana = agent_for(world)
    world["users"]["ana"] = {}
    assert "nothing is saved yet" in ask_to_delete(world, ana)
