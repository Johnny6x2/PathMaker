from functools import lru_cache

from pymongo import ASCENDING, DESCENDING, MongoClient

from pathmaker import config

# an account that is not used for this many days is deleted
# (changing it later also means changing the indexes that already exist in mongo)
INACTIVE_DAYS = 30


# lru_cache so we only connect once, not on every query
@lru_cache(maxsize=1)
def get_db():
    if not config.MONGODB_URI:
        raise RuntimeError("MONGODB_URI is missing from .env")
    client = MongoClient(config.MONGODB_URI, serverSelectionTimeoutMS=10_000, tz_aware=True)
    db = client[config.MONGODB_DB]

    # no need to create the collections, mongo does it on the first insert
    # unique = mongo refuses two users with the same username (store.py fills it in from the Google id)
    db.users.create_index("username", unique=True)
    db.conversations.create_index([("user_id", ASCENDING), ("conversation_id", ASCENDING)], unique=True)
    # this one is just to make the sidebar list fast
    db.conversations.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    # TTL index = mongo itself deletes each document once its last_active is older than INACTIVE_DAYS
    # it works document by document, so deleting a user does not delete their chats: all three collections need it
    # documents without last_active are never deleted
    for collection in (db.users, db.conversations, db.files):
        collection.create_index("last_active", expireAfterSeconds=INACTIVE_DAYS * 24 * 60 * 60)
    return db
