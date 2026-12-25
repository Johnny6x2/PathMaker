# Chat history in mongo. Always filter by user_id here, otherwise people can open each other's chats
from datetime import UTC, datetime

from pathmaker.db import get_db

TITLE_LENGTH = 40  # characters shown in the sidebar


def save_conversation(user_id, conversation_id, messages):
    now = datetime.now(UTC)
    # the title is just the start of the first message
    title = messages[0]["text"][:TITLE_LENGTH] if messages else ""
    # upsert = create it if it is not there yet
    # setOnInsert only runs that first time, so title and created_at never change
    get_db().conversations.update_one(
        {"user_id": user_id, "conversation_id": conversation_id},
        {"$set": {"messages": messages, "updated_at": now}, "$setOnInsert": {"title": title, "created_at": now}},
        upsert=True,
    )


def load_conversation(user_id, conversation_id):
    found = get_db().conversations.find_one({"user_id": user_id, "conversation_id": conversation_id})
    return found["messages"] if found else []


def list_conversations(user_id):
    # only id and title, no need to bring all the messages for the sidebar
    found = get_db().conversations.find({"user_id": user_id}, {"_id": 0, "conversation_id": 1, "title": 1})
    # -1 = newest first
    return [(c["conversation_id"], c["title"]) for c in found.sort("updated_at", -1)]
