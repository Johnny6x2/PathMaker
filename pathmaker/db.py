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
    db.conversations.create_index([("user_id", ASCENDING), ("conversation_id", ASCENDING)], unique=True)
    # this one is just to make the sidebar list fast
    db.conversations.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    # TTL index = mongo itself deletes each document once its last_active is older than config.INACTIVE_DAYS
    # it works document by document, so deleting a user does not delete their chats: all three collections need it
    # documents without last_active are never deleted
    for collection in (db.users, db.conversations, db.files):
        collection.create_index("last_active", expireAfterSeconds=config.INACTIVE_DAYS * 24 * 60 * 60)
    return db
