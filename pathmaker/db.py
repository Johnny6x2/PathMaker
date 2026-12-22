from functools import lru_cache

from pymongo import ASCENDING, DESCENDING, MongoClient

from pathmaker import config


# lru_cache so we only connect once, not on every query
@lru_cache(maxsize=1)
def get_db():
    if not config.MONGODB_URI:
        raise RuntimeError("MONGODB_URI is missing from .env")
    client = MongoClient(config.MONGODB_URI, serverSelectionTimeoutMS=10_000, tz_aware=True)
    db = client[config.MONGODB_DB]

    # no need to create the collections, mongo does it on the first insert
    # unique = mongo refuses a second account with the same username
    db.users.create_index("username", unique=True)
    db.conversations.create_index([("user_id", ASCENDING), ("conversation_id", ASCENDING)], unique=True)
    # this one is just to make the sidebar list fast
    db.conversations.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    return db
