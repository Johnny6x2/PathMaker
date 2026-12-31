# The only file that reads and writes mongo. Always filter by user_id for student data, otherwise people can open each other's chats
from datetime import UTC, datetime

from pathmaker.db import get_db

TITLE_LENGTH = 40  # characters shown in the sidebar



#################################### User in Data Base

### 1. Save
def save_user(user_id, data):
    # upsert: someone who signs in with Google has no record until the first save
    # last_active starts the 30 days, without it mongo would never delete this user
    now = datetime.now(UTC)
    get_db().users.update_one(
        {"_id": user_id},
        {"$set": {**data, "last_active": now}, "$setOnInsert": {"created_at": now}},
        upsert=True)



### 2. Load
def load_user(user_id):
    return get_db().users.find_one({"_id": user_id})

### 3. Clear 
def clear_user(user_id):
    get_db().users.update_one({"_id": user_id}, {"$unset": {"profile": "", "cv": "", "schedule": "", "feedback": "", "next_steps": "", "questions": ""}})
    
### 4. Mark as active
def mark_active(user_id):
    # runs when the user opens the app and starts their 30 days again
    # chats and files too, otherwise mongo would delete the old ones of someone who still uses the app
    # no upsert: someone who has not saved anything yet has nothing to delete
    now = {"$set": {"last_active": datetime.now(UTC)}}
    get_db().users.update_one({"_id": user_id}, now)
    get_db().conversations.update_many({"user_id": user_id}, now)
    get_db().files.update_many({"user_id": user_id}, now)



#################################### Conversations

### 1. Save

def save_conversation(user_id, conversation_id, messages):
    now = datetime.now(UTC)
    # the title is just the start of the first message
    title = messages[0]["text"][:TITLE_LENGTH] if messages else ""
    # upsert = create it if it is not there yet
    # setOnInsert only runs that first time, so title and created_at never change
    # last_active is what mongo checks to delete the chat after 30 days without activity
    get_db().conversations.update_one(
        {"user_id": user_id, "conversation_id": conversation_id},
        {"$set": {"messages": messages, "updated_at": now, "last_active": now}, "$setOnInsert": {"title": title, "created_at": now}},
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
    # last_active is what mongo checks to delete the file after 30 days without activity
    get_db().files.insert_one({"user_id": user_id, "conversation_id": conversation_id, "data": file[0], "mime_type": file[1],
                               "last_active": datetime.now(UTC)})




### 2. Load
def load_files(user_id, conversation_id):  # last 5, oldest first
    found = get_db().files.find({"user_id": user_id, "conversation_id": conversation_id})
    return list(found.sort("_id", -1).limit(5))[::-1]



#################################### Companies in Data Base

### 1. Load
def load_companies():
    # the same for every student, so there is no user_id here
    # without _id: the model can't use a mongo ObjectId
    return list(get_db().companies.find({}, {"_id": 0}))
