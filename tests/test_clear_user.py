"""store.clear_user removes the profile, CV, schedule, feedback, next steps and questions of one user and nothing else.
Runs against the real cluster, in a temporary database that is dropped at the end. Skipped when MONGODB_URI is not set."""
import uuid

import pytest
from pymongo.errors import OperationFailure

from pathmaker import config, store
from pathmaker.db import get_db

pytestmark = pytest.mark.skipif(not config.MONGODB_URI, reason="MONGODB_URI is not set")

CHAT = [{"role": "user", "text": "Hello"}, {"role": "model", "text": "Hi!"}]
FULL = {"profile": {"field_of_study": "Data Science"}, "cv": {"name": "Fictional Person"},
        "schedule": [{"company": "DataCorp", "start": "10:00", "end": "10:20"}], "feedback": {"DataCorp": "Great talk"},
        "next_steps": [{"id": 1, "text": "Email DataCorp", "done": False}],
        "questions": {"DataCorp": [{"id": 1, "question": "Do you hire interns?", "answer": None, "asked": False}]}}


@pytest.fixture(scope="module", autouse=True)
def temporary_database():
    original = config.MONGODB_DB
    config.MONGODB_DB = f"pathmaker_test_{uuid.uuid4().hex[:8]}"
    get_db.cache_clear()
    db = get_db()
    yield
    try:
        db.client.drop_database(db.name)
    except OperationFailure:  # a database user without the right to drop a whole database
        for name in db.list_collection_names():
            db.drop_collection(name)
    db.client.close()
    get_db.cache_clear()
    config.MONGODB_DB = original


def test_clear_user_removes_all_the_saved_fields_and_keeps_the_account_alive():
    user = f"ana-{uuid.uuid4().hex[:8]}"
    store.save_user(user, FULL)
    store.clear_user(user)
    record = store.load_user(user)
    assert not any(field in record for field in FULL)
    assert "last_active" in record  # still expires normally after 30 days


def test_clear_user_leaves_another_user_and_the_chats_alone():
    suffix = uuid.uuid4().hex[:8]
    ana, bob = f"ana-{suffix}", f"bob-{suffix}"
    store.save_user(ana, FULL)
    store.save_user(bob, FULL)
    store.save_conversation(ana, "chat-1", CHAT)
    store.clear_user(ana)
    assert all(field in store.load_user(bob) for field in FULL)
    assert store.load_conversation(ana, "chat-1") == CHAT  # past chats stay, as the app says


def test_clear_user_on_someone_who_never_saved_anything_creates_nothing():
    user = f"nobody-{uuid.uuid4().hex[:8]}"
    store.clear_user(user)
    assert store.load_user(user) is None
