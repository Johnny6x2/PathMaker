"""User accounts. Passwords are never stored, only a salted hash of them."""
import hashlib
import hmac
import os
from datetime import UTC, datetime

from pymongo.errors import DuplicateKeyError

from pathmaker.db import get_db

MIN_PASSWORD_LENGTH = 8


def _hash_password(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=5)


def _clean_username(username):
    """Ana, ana and ' ana ' are all the same account."""
    return username.strip().lower()


def create_user(username, password):
    """Create an account and return its id. Raises ValueError with a message for the user."""
    username = _clean_username(username)
    if not username:
        raise ValueError("Choose a username.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")
    salt = os.urandom(16)
    user = {
        "username": username,
        "salt": salt,
        "password_hash": _hash_password(password, salt),
        "created_at": datetime.now(UTC),
    }
    try:
        return get_db().users.insert_one(user).inserted_id
    except DuplicateKeyError:
        raise ValueError("That username is already taken.") from None


def log_in(username, password):
    """Return the user's id, or None if the username or the password is wrong."""
    user = get_db().users.find_one({"username": _clean_username(username)})
    if user and hmac.compare_digest(_hash_password(password, user["salt"]), user["password_hash"]):
        return user["_id"]
    return None
