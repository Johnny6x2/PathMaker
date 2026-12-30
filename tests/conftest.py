"""Runs before every test: empty keys, so nothing is sent to Langfuse even if your .env has real ones."""
import os

os.environ["LANGFUSE_PUBLIC_KEY"] = ""
os.environ["LANGFUSE_SECRET_KEY"] = ""
os.environ.setdefault("GOOGLE_API_KEY", "test-key")