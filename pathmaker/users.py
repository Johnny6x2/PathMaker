import hashlib
import hmac
import os
from datetime import UTC, datetime

from pymongo.errors import DuplicateKeyError

from pathmaker.db import get_db

MIN_PASSWORD_LENGTH = 8



### 1. Username

def _clean_username(username):
    # so "Ana" and "ana " are the same account
    return username.strip().lower()



### 2. Password

# we never save the real password, only this hash
# n, r and p make it slow on purpose, so guessing passwords takes forever
# (changing them breaks the login of every existing account)
def _hash_password(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=5)



### 3. Sign in

def create_user(username, password):
    # the ValueError messages are shown to the user in app.py
    username = _clean_username(username)
    if not username:
        raise ValueError("Choose a username.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")
    salt = os.urandom(16)  # random per user, so two equal passwords get different hashes
    user = {
        "username": username,
        "salt": salt,
        "password_hash": _hash_password(password, salt),
        "created_at": datetime.now(UTC)}
    try:
        return get_db().users.insert_one(user).inserted_id
    except DuplicateKeyError:
        raise ValueError("That username is already taken.") from None



### 4. Log in

def log_in(username, password):
    # returns None if it fails, without saying if it was the username or the password
    user = get_db().users.find_one({"username": _clean_username(username)})
    # hash what they typed with the same salt and see if it matches
    if user and hmac.compare_digest(_hash_password(password, user["salt"]), user["password_hash"]):
        return user["_id"]
    return None
