"""The MongoDB connection, shared by the whole app."""
from functools import lru_cache

from pymongo import ASCENDING, DESCENDING, MongoClient

from pathmaker import config


@lru_cache(maxsize=1)
def get_db():
    """Connect on first use, then keep reusing the same connection."""
    if not config.MONGODB_URI:
        raise RuntimeError("MONGODB_URI is missing from .env")
    client = MongoClient(config.MONGODB_URI, serverSelectionTimeoutMS=10_000, tz_aware=True)
    db = client[config.MONGODB_DB]
    # MongoDB creates the collections by itself. These indexes also enforce the rules:
    # one account per username, and one document per conversation of a user.
    db.users.create_index("username", unique=True)
    db.conversations.create_index([("user_id", ASCENDING), ("conversation_id", ASCENDING)], unique=True)
    db.conversations.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    return db
