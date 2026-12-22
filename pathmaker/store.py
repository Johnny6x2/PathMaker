"""Chat history. Every query includes the user's id, so nobody can open another user's chats."""
from datetime import UTC, datetime

from pathmaker.db import get_db

TITLE_LENGTH = 40


def save_conversation(user_id, conversation_id, messages):
    """Write the messages of one conversation of a user."""
    now = datetime.now(UTC)
    title = messages[0]["text"][:TITLE_LENGTH] if messages else ""
    get_db().conversations.update_one(
        {"user_id": user_id, "conversation_id": conversation_id},
        {"$set": {"messages": messages, "updated_at": now}, "$setOnInsert": {"title": title, "created_at": now}},
        upsert=True,
    )


def load_conversation(user_id, conversation_id):
    """Read the messages of one conversation. Returns [] if this user has no such conversation."""
    found = get_db().conversations.find_one({"user_id": user_id, "conversation_id": conversation_id})
    return found["messages"] if found else []


def list_conversations(user_id):
    """Return the id and title of each of the user's conversations, most recent first."""
    found = get_db().conversations.find({"user_id": user_id}, {"_id": 0, "conversation_id": 1, "title": 1})
    return [(c["conversation_id"], c["title"]) for c in found.sort("updated_at", -1)]
