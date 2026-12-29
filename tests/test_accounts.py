"""Runs against the real cluster, in a temporary database that is dropped at the end."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from pathmaker import config, store
from pathmaker.db import INACTIVE_DAYS, get_db

pytestmark = pytest.mark.skipif(not config.MONGODB_URI, reason="MONGODB_URI is not set")


@pytest.fixture(scope="module", autouse=True)
def temporary_database():
    original = config.MONGODB_DB
    config.MONGODB_DB = f"pathmaker_test_{uuid.uuid4().hex[:8]}"
    get_db.cache_clear()
    db = get_db()
    yield
    db.client.drop_database(db.name)
    db.client.close()
    get_db.cache_clear()
    config.MONGODB_DB = original


def test_google_users_are_saved_without_passwords():
    store.save_user("google-sub-1", {"profile": {"degree": "Data Science"}})
    store.save_user("google-sub-2", {"profile": {"degree": "Economics"}})
    saved = store.load_user("google-sub-1")
    assert saved["profile"] == {"degree": "Data Science"}
    assert set(saved) == {"_id", "username", "created_at", "last_active", "profile"}
    assert store.load_user("google-sub-2")["profile"] == {"degree": "Economics"}


def test_history_belongs_to_its_user():
    first = "google-sub-1"
    second = "google-sub-2"
    messages = [{"role": "user", "text": "Hello"}, {"role": "model", "text": "Hi!"}]
    store.save_conversation(first, "chat-1", messages[:1])
    store.save_conversation(first, "chat-1", messages)
    store.save_conversation(first, "chat-2", [{"role": "user", "text": "Newer"}])

    assert store.load_conversation(first, "chat-1") == messages
    assert store.list_conversations(first) == [("chat-2", "Newer"), ("chat-1", "Hello")]
    assert store.load_conversation(second, "chat-1") == []
    assert store.list_conversations(second) == []


def test_inactive_data_expires_and_opening_the_app_restarts_the_days():
    db = get_db()
    store.save_user("active", {"profile": {}})
    store.save_conversation("active", "chat-1", [{"role": "user", "text": "Hello"}])
    store.save_file("active", "chat-1", (b"cv", "application/pdf"))
    store.save_user("other", {"profile": {}})
    # 20 days and not 30, so mongo does not delete them in the middle of the test
    old = datetime.now(UTC) - timedelta(days=20)
    collections = (db.users, db.conversations, db.files)
    for collection in collections:
        # every saved document must have last_active, otherwise mongo never deletes it
        assert collection.count_documents({"last_active": {"$exists": False}}) == 0
        assert collection.index_information()["last_active_1"]["expireAfterSeconds"] == INACTIVE_DAYS * 24 * 60 * 60
        collection.update_many({}, {"$set": {"last_active": old}})

    store.mark_active("active")
    a_minute_ago = datetime.now(UTC) - timedelta(minutes=1)
    assert db.users.find_one({"_id": "active"})["last_active"] > a_minute_ago
    assert db.conversations.find_one({"user_id": "active"})["last_active"] > a_minute_ago
    assert db.files.find_one({"user_id": "active"})["last_active"] > a_minute_ago
    # another user's days are not touched
    assert db.users.find_one({"_id": "other"})["last_active"] < a_minute_ago


def test_mark_active_does_not_create_a_user():
    store.mark_active("never-saved")
    assert store.load_user("never-saved") is None
