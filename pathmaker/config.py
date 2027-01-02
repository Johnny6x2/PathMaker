"""
Central configuration.

Everything you change often lives here, not scattered across the code.
This is the minimal version of the "Centralized Configuration" the final
project requires.
"""
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Explicit path: without it, load_dotenv also searches parent folders and may
# pick up a .env that is not yours, hiding the error.
load_dotenv(Path(__file__).parent.parent / ".env")

# Model responses can contain any character. Without this, an emoji in a
# reply crashes the script on a Windows console.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

# The SDK warns about automatic function calling on every request, even when
# no tools are involved. That is noise, so silence this logger only.
logging.getLogger("google_genai.models").setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parent.parent  # the project folder

API_KEY = os.getenv("GOOGLE_API_KEY")

# MongoDB: user accounts and their chat history.
MONGODB_URI = os.getenv("MONGODB_URI") or os.getenv("MongoDB_URI")  # names are case-sensitive on Mac and Linux
MONGODB_DB = os.getenv("MONGODB_DB", "pathmaker")

# Fixed model id: Google retires models on its own schedule, and then we change it here.
# Stronger option: gemini-3.8-flash.
MODEL = "gemini-3.5-flash-lite"

# Google's model is sometimes overloaded (500, 503 or 504). A call is tried this many times in total,
# waiting RETRY_PAUSE seconds between tries.
MODEL_ATTEMPTS = 3
RETRY_PAUSE = 2
QUOTA_ATTEMPTS = 3  # tries in total after a 429 (limit reached)
QUOTA_PAUSE = 10  # seconds between those tries
MAX_CHARS = 2000
MAX_FILES = 3

# Schedule: minutes planned for each company stand.
VISIT_MINUTES = 20

# An account that is not used for this many days is deleted.
# Changing it later also means changing the indexes that already exist in MongoDB (see db.py).
INACTIVE_DAYS = 30

# Tracing (Langfuse). Without both keys, tracing stays off and the app still works.
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
LANGFUSE_BASE_URL = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com")  # EU region
LANGFUSE_ENVIRONMENT = os.getenv("LANGFUSE_TRACING_ENVIRONMENT", "default")  # "production" on Streamlit Cloud
TRACING = bool(LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY) and (
    os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() != "false"
)
# false (default): traces keep timings, tokens and errors, never what the student wrote.
TRACE_CONTENT = os.getenv("TRACE_CONTENT", "false").lower() == "true"