# Chat history in mongo. Always filter by user_id here, otherwise people can open each other's chats
from datetime import UTC, datetime

from pathmaker.db import get_db

TITLE_LENGTH = 40  # characters shown in the sidebar



#################################### User in Data Base

### 1. Save
def save_user(user_id, data):
    # upsert: someone who signs in with Google has no record until the first save
    # username is only a placeholder: the unique username index treats a missing one as null, so a second user would be refused
    get_db().users.update_one(
        {"_id": user_id},
        {"$set": data, "$setOnInsert": {"username": f"google:{user_id}", "created_at": datetime.now(UTC)}},
        upsert=True)



### 2. Load
def load_user(user_id):
    return get_db().users.find_one({"_id": user_id})



#################################### Conversations

### 1. Save

def save_conversation(user_id, conversation_id, messages):
    now = datetime.now(UTC)
    # the title is just the start of the first message
    title = messages[0]["text"][:TITLE_LENGTH] if messages else ""
    # upsert = create it if it is not there yet
    # setOnInsert only runs that first time, so title and created_at never change
    get_db().conversations.update_one(
        {"user_id": user_id, "conversation_id": conversation_id},
        {"$set": {"messages": messages, "updated_at": now}, "$setOnInsert": {"title": title, "created_at": now}},
        upsert=True)



### 2. Load

def load_conversation(user_id, conversation_id):
    found = get_db().conversations.find_one({"user_id": user_id, "conversation_id": conversation_id})
    return found["messages"] if found else []



### 3. List

def list_conversations(user_id):
    # only id and title, no need to bring all the messages for the sidebar
    found = get_db().conversations.find({"user_id": user_id}, {"_id": 0, "conversation_id": 1, "title": 1})
    # -1 = newest first
    return [(c["conversation_id"], c["title"]) for c in found.sort("updated_at", -1)]



### 4. Delete conversation

def delete_conversation(user_id, conversation_id):
    mine = {"user_id": user_id, "conversation_id": conversation_id}
    get_db().files.delete_many(mine)
    get_db().conversations.delete_one(mine)



### 5. Delete account

def delete_account(user_id):
    # the user goes last: if something fails halfway, they can still log in and try again
    get_db().files.delete_many({"user_id": user_id})
    get_db().conversations.delete_many({"user_id": user_id})
    get_db().users.delete_one({"_id": user_id})  # also removes the profile and the CV



#################################### Files in Data Base

### 1. Save
def save_file(user_id, conversation_id, file):
    get_db().files.insert_one({"user_id": user_id, "conversation_id": conversation_id, "data": file[0], "mime_type": file[1]})




### 2. Load
def load_files(user_id, conversation_id):  # last 5, oldest first
    found = get_db().files.find({"user_id": user_id, "conversation_id": conversation_id})
    return list(found.sort("_id", -1).limit(5))[::-1]
