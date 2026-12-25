"""Runs against the real cluster, in a temporary database that is dropped at the end."""
import uuid

import pytest

from pathmaker import config, store, users
from pathmaker.db import get_db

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


def test_sign_up_and_log_in():
    user_id = users.create_user("Ana", "correct horse")
    assert users.log_in(" ana ", "correct horse") == user_id
    assert users.log_in("ana", "wrong password") is None
    assert users.log_in("nobody", "correct horse") is None
    with pytest.raises(ValueError, match="taken"):
        users.create_user("ANA", "another password")


def test_rejects_bad_sign_ups():
    with pytest.raises(ValueError):
        users.create_user("  ", "long enough")
    with pytest.raises(ValueError):
        users.create_user("short", "1234567")


def test_password_is_not_stored():
    users.create_user("carla", "my secret password")
    assert "my secret password" not in str(get_db().users.find_one({"username": "carla"}))


def test_history_belongs_to_its_user():
    first = users.create_user("first", "password one")
    second = users.create_user("second", "password two")
    messages = [{"role": "user", "text": "Hello"}, {"role": "model", "text": "Hi!"}]
    store.save_conversation(first, "chat-1", messages[:1])
    store.save_conversation(first, "chat-1", messages)
    store.save_conversation(first, "chat-2", [{"role": "user", "text": "Newer"}])

    assert store.load_conversation(first, "chat-1") == messages
    assert store.list_conversations(first) == [("chat-2", "Newer"), ("chat-1", "Hello")]
    assert store.load_conversation(second, "chat-1") == []
    assert store.list_conversations(second) == []
