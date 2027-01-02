import json
from pathlib import Path

from pathmaker.db import get_db

companies = json.loads((Path(__file__).parent / "companies.json").read_text(encoding="utf-8"))
for company in companies:
    get_db().companies.replace_one({"name": company["name"]}, company, upsert=True)
print(len(companies), "companies saved")