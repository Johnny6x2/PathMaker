"""One user must never reach another user's data. Runs against the real cluster,
in a temporary database that is dropped at the end. Skipped when MONGODB_URI is not set."""
import uuid

import pytest
from pymongo.errors import OperationFailure

from pathmaker import config, store
from pathmaker.db import get_db

pytestmark = pytest.mark.skipif(not config.MONGODB_URI, reason="MONGODB_URI is not set")

CHAT = [{"role": "user", "text": "Hello"}, {"role": "model", "text": "Hi!"}]
FILE = (b"%PDF fake bytes", "application/pdf")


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


@pytest.fixture
def alice_and_bob():
    suffix = uuid.uuid4().hex[:8]
    return f"alice-{suffix}", f"bob-{suffix}"


def fill(user_id):
    """Gives a user a profile, a CV, one conversation and one file."""
    store.save_user(user_id, {"profile": {"field_of_study": "Data Science"}, "cv": {"name": "Fictional Person"}})
    store.save_conversation(user_id, "chat-1", CHAT)
    store.save_file(user_id, "chat-1", FILE)


def test_conversations_are_private(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    assert store.load_conversation(alice, "chat-1") == CHAT
    assert store.load_conversation(bob, "chat-1") == []
    assert store.list_conversations(bob) == []


def test_profile_and_cv_are_private(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    assert store.load_user(alice)["cv"]["name"] == "Fictional Person"
    assert store.load_user(bob) is None


def test_files_are_private(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    assert len(store.load_files(alice, "chat-1")) == 1
    assert store.load_files(bob, "chat-1") == []


def test_one_user_cannot_delete_another_users_chat(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    store.delete_conversation(bob, "chat-1")  # same chat id, different owner
    assert store.load_conversation(alice, "chat-1") == CHAT
    assert len(store.load_files(alice, "chat-1")) == 1


def test_deleting_an_account_removes_it_all_and_leaves_others_alone(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    fill(bob)
    store.delete_account(alice)
    assert store.load_user(alice) is None
    assert store.list_conversations(alice) == []
    assert store.load_files(alice, "chat-1") == []
    assert store.load_conversation(bob, "chat-1") == CHAT
    assert store.load_user(bob)["cv"]["name"] == "Fictional Person"
    assert len(store.load_files(bob, "chat-1")) == 1
