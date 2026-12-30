"""Accounts expire after config.INACTIVE_DAYS without use. Runs against the real cluster, in a temporary database that is dropped at the end. Skipped when MONGODB_URI is not set. The last test waits for MongoDB's own cleanup (about a minute), so it only runs with RUN_SLOW_TESTS=1."""
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pymongo.errors import OperationFailure

from pathmaker import config, store
from pathmaker.db import get_db

pytestmark = pytest.mark.skipif(not config.MONGODB_URI, reason = "MONGODB_URI is not set")

CHAT = [{"role": "user", "text": "Hello"}, {"role": "model", "text": "Hi!"}]
FILE = (b"%PDF fake bytes", "application/pdf")
COLLECTIONS = ("users", "conversations", "files")

@pytest.fixture(scope = "module", autouse = True)
def temporary_database():
    original = config.MONGODB_DB
    config.MONGODB_DB = f"pathmaker_test_{uuid.uuid4().hex[:8]}"
    get_db.cache_clear()
    db = get_db()
    yield
    try:
        db.client.drop_database(db.name)
    except OperationFailure:  #database user without the right to drop a whole database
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
    """Gives a user a profile, one conversation and one file."""
    store.save_user(user_id, {"profile": {"field_of_study": "Data Science"}})
    store.save_conversation(user_id, "chat-1", CHAT)
    store.save_file(user_id, "chat-1", FILE)

def dates(user_id):
    """The last_active date of the user's record, conversation and file."""
    db = get_db()
    return {
        "users": db.users.find_one({"_id": user_id})["last_active"],
        "conversations": db.conversations.find_one({"user_id": user_id})["last_active"],
        "files": db.files.find_one({"user_id": user_id})["last_active"]}

def backdate(user_id, days):
    """Pretends the user was last active this many days ago."""
    old = {"$set": {"last_active": datetime.now(UTC) - timedelta(days = days)}}
    db = get_db()
    db.users.update_one({"_id": user_id}, old)
    db.conversations.update_many({"user_id": user_id}, old)
    db.files.update_many({"user_id": user_id}, old)

def is_recent(date):
    return datetime.now(UTC) - date < timedelta(minutes = 5)

def test_all_three_collections_have_the_expiry_index():
    db = get_db()
    for name in COLLECTIONS:
        index = db[name].index_information().get("last_active_1")
        assert index is not None, f"{name} has no index on last_active"
        assert index["expireAfterSeconds"] == config.INACTIVE_DAYS * 24 * 60 * 60

def test_the_expiry_is_30_days():
    assert config.INACTIVE_DAYS == 30  #the sign-in page and the compliance text say 30 days

def test_saving_sets_the_date_everywhere(alice_and_bob):
    alice, _ = alice_and_bob
    fill(alice)
    assert all(is_recent(date) for date in dates(alice).values())


def test_opening_the_app_refreshes_only_that_users_data(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    fill(bob)
    backdate(alice, 29)
    backdate(bob, 29)
    store.mark_active(alice)
    assert all(is_recent(date) for date in dates(alice).values())
    assert all(datetime.now(UTC) - date > timedelta(days = 28) for date in dates(bob).values())


def test_opening_the_app_does_not_create_a_user(alice_and_bob):
    alice, _ = alice_and_bob
    store.mark_active(alice)  #nothing saved yet, so there is nothing to keep alive
    assert store.load_user(alice) is None


def test_saving_again_keeps_the_account_alive(alice_and_bob):
    alice, _ = alice_and_bob
    fill(alice)
    backdate(alice, 29)
    store.save_conversation(alice, "chat-1", CHAT + [{"role": "user", "text": "More"}])
    assert is_recent(dates(alice)["conversations"])


@pytest.mark.skipif(not os.getenv("RUN_SLOW_TESTS"), reason = "slow: waits for MongoDB's cleanup, set RUN_SLOW_TESTS=1")
def test_mongodb_really_deletes_expired_data_and_keeps_the_rest(alice_and_bob):
    alice, bob = alice_and_bob
    fill(alice)
    fill(bob)
    backdate(alice, config.INACTIVE_DAYS + 1)
    deadline = time.time() + 180  #MongoDB checks about once a minute
    while time.time() < deadline:
        gone = (store.load_user(alice) is None and store.list_conversations(alice) == []
                and store.load_files(alice, "chat-1") == [])
        if gone:
            break
        time.sleep(5)
    assert gone, "expired data was still there after 3 minutes"
    assert store.load_user(bob) is not None
    assert store.load_conversation(bob, "chat-1") == CHAT
    assert len(store.load_files(bob, "chat-1")) == 1