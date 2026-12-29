from pymongo.errors import PyMongoError
from pathmaker.db import get_db
from google.genai import types
from pathmaker import config, llm

import json
from datetime import datetime, timedelta
from functools import wraps

from pathmaker import config, llm, prompts, schemas, store


# ----------------------------------------- Complementary Functions -------------------------------------------



def _load_companies():
    # without _id: the model can't use a mongo ObjectId
    return list(get_db().companies.find({}, {"_id": 0}))



def _find_company(name):
    for c in _load_companies():
        if c["name"].lower() == name.lower():
            return c
    return None



def list_companies() -> dict:
    """List every company at the career fair, with its roles."""
    try:
        return {"companies": [{"name": c["name"], "roles": c["roles"]} for c in _load_companies()]}
    except (PyMongoError, RuntimeError):
        return {"error": "Company data is not available right now."}



def _safe(tool):
    """If a tool fails, the model gets an error message instead of the whole reply crashing."""
    @wraps(tool)  # keeps the name, arguments and docstring the model reads
    def wrapper(*args, **kwargs):
        try:
            return tool(*args, **kwargs)
        except Exception as error:
            print(f"{tool.__name__} failed:", error)
            return {"error": "This is not available right now."}
    return wrapper



# ----------------------------------------- Companies Tools -------------------------------------------



def match_companies(field_of_study: str = "", interests: list[str] = []) -> dict:
    """Find career fair companies that fit the student's field of study and interests."""
    try:
        companies = _load_companies()
    except (PyMongoError, RuntimeError):
        return {"error": "Company data is not available right now."}
    wanted = [w.lower() for w in [field_of_study] + interests if w]
    results = []
    for c in companies:
        text = (c["field"] + " " + " ".join(c["roles"]) + " " + " ".join(c["keywords"])).lower()
        score = sum(w in text for w in wanted)
        if score > 0:
            results.append({"name": c["name"], "roles": c["roles"], "score": score})
    if not results:
        return {"error": "No companies match. Ask the student for more details."}
    results.sort(key=lambda r: r["score"], reverse=True)
    return {"matches": results[:3]}



def get_company_info(name: str) -> dict:
    """Get details about one company: what it does, open roles, LinkedIn page and Open Day date."""
    try:
        companies = _load_companies()
    except (PyMongoError, RuntimeError):
        return {"error": "Company data is not available right now."}
    for c in companies:
        if c["name"].lower() == name.lower():
            return c
    return {"error": f"Company '{name}' not found. Use match_companies to see valid names."}



# ----------------------------------------- Student Tools -------------------------------------------



class StudentTools:
    def __init__(self, user_id):
        self.user_id = user_id
        self.pending = {}  # changes proposed in this message
        self.asked = {}  # changes proposed in the previous message, which the student can now accept
        self.done = []

    def new_message(self):
        self.asked, self.pending = self.pending, {}
        self.done = []

    def _approved(self, key, value, confirmed):
        # the model can't confirm by itself: the change must have been proposed one message before
        if confirmed and key in self.asked:
            return True
        self.pending[key] = value
        return False

    def all(self):
        return [self.get_schedule, self.build_schedule, self.add_to_schedule, self.remove_from_schedule,
            self.generate_questions, self.suggest_next_step, self.save_feedback,
            self.get_feedback, self.delete_feedback, self.adjust_schedule]

    def _user(self):
        return store.load_user(self.user_id) or {}

    def _context(self, company):
        return (f"Student profile: {json.dumps(self._user().get('profile', {}))}\n"
                f"Company: {json.dumps(company, default=str)}")



    # --- Tool 3: Schedule ---

    def _plan(self, names):
        """Puts the companies, in order, inside the student's free time. Returns (schedule, did_not_fit)."""
        windows = self._user().get("profile", {}).get("availability", [])
        schedule, waiting = [], list(names)
        visit = timedelta(minutes=config.VISIT_MINUTES)
        for window in sorted(windows, key=lambda w: w["start"].zfill(5)):
            time = datetime.strptime(window["start"], "%H:%M")
            end = datetime.strptime(window["end"], "%H:%M")
            while waiting and time + visit <= end:
                schedule.append({"company": waiting.pop(0), "start": f"{time:%H:%M}", "end": f"{time + visit:%H:%M}"})
                time += visit
        return schedule, waiting

    def _save_schedule(self, new, confirmed):
        old = self._user().get("schedule", [])
        if new != old:
            if not self._approved(("schedule", json.dumps(new)), new, confirmed):
                return {"needs_confirmation": "Save this schedule?", "current": old, "new": new}
            store.save_user(self.user_id, {"schedule": new})
        self.done.append(True)
        return {"saved_schedule": new}

    @_safe
    def get_schedule(self) -> dict:
        """Show the student's saved schedule."""
        return {"schedule": self._user().get("schedule", [])}

    @_safe
    def build_schedule(self, companies: list[str], confirmed: bool = False) -> dict:
        """Build a whole new schedule, replacing the old one. To add or move one company, use add_to_schedule.
        Set confirmed to True only after the student said yes."""
        names = []
        for name in companies:
            found = _find_company(name)
            if found is None:
                return {"error": f"Company '{name}' not found."}
            if found["name"] not in names:
                names.append(found["name"])
        schedule, waiting = self._plan(names)
        if not schedule:
            return {"error": "No visit fits. Ask the student when they are free."}
        return {**self._save_schedule(schedule, confirmed), "did_not_fit": waiting}

    @_safe
    def add_to_schedule(self, company: str, start: str = "", replace: bool = False, confirmed: bool = False) -> dict:
        """Add one company, or move it, without changing the other visits.
        start is HH:MM; leave it empty for the next free time. Set replace to True only if the student
        wants to take that time from another company. Set confirmed to True only after they said yes."""
        found = _find_company(company)
        if not self._user().get("profile", {}).get("availability"):
            return {"error": "Availability unknown. Ask the student when they are free. Do not offer to save."}
        if found is None:
            return {"error": f"Company '{company}' not found."}
        others = [v for v in self._user().get("schedule", []) if v["company"] != found["name"]]

        def clashes(slot):
            return [v for v in others if slot["start"] < v["end"] and slot["end"] > v["start"]]

        slots, _ = self._plan([found["name"]] * 100)  # every possible visit in the free time
        free = [slot for slot in slots if not clashes(slot)]
        if start:
            begin = datetime.strptime(start, "%H:%M")
            end = begin + timedelta(minutes=config.VISIT_MINUTES)
            slot = {"company": found["name"], "start": f"{begin:%H:%M}", "end": f"{end:%H:%M}"}
            windows = self._user().get("profile", {}).get("availability", [])
            if not any(w["start"].zfill(5) <= slot["start"] and slot["end"] <= w["end"].zfill(5) for w in windows):
                return {"error": "The student is not free at that time."}
            if clashes(slot) and not replace:
                return {"error": "That time is taken. Ask: replace it, or use the next free time?",
                        "taken_by": clashes(slot), "next_free": free[0]["start"] if free else None}
        elif free:
            slot = free[0]
        else:
            return {"error": "There is no free time left for another visit."}
        new = [v for v in others if v not in clashes(slot)] + [slot]
        return self._save_schedule(sorted(new, key=lambda v: v["start"]), confirmed)

    @_safe
    def remove_from_schedule(self, company: str, confirmed: bool = False) -> dict:
        """Remove one company from the schedule.
        Set confirmed to True only after the student said yes."""
        old = self._user().get("schedule", [])
        new = [v for v in old if v["company"].lower() != company.lower()]
        if new == old:
            return {"note": f"'{company}' is not in the schedule."}
        return self._save_schedule(new, confirmed)



    def _fits(self, visit):
        windows = self._user().get("profile", {}).get("availability", [])
        return any(w["start"].zfill(5) <= visit["start"] and visit["end"] <= w["end"].zfill(5)
                for w in windows)



    @_safe
    def adjust_schedule(self, confirmed: bool = False) -> dict:
        """Move or remove visits that no longer fit the student's availability.
        Set confirmed to True only after the student said yes."""
        old = self._user().get("schedule", [])
        new = [v for v in old if self._fits(v)]
        affected = [v for v in old if v not in new]
        if not affected:
            return {"note": "All visits still fit."}

        slots, _ = self._plan(["?"] * 100)  # every possible slot
        removed = []
        for visit in affected:
            slot = next((s for s in slots if not any(
                s["start"] < v["end"] and s["end"] > v["start"] for v in new)), None)
            if slot:
                new.append({**slot, "company": visit["company"]})
            else:
                removed.append(visit["company"])

        new.sort(key=lambda v: v["start"])
        return {**self._save_schedule(new, confirmed), "affected": affected, "removed": removed}



    # --- Tool 4: Questions ---

    @_safe
    def generate_questions(self, company: str) -> dict:
        """Write questions the student can ask at a company's stand."""
        found = _find_company(company)
        if found is None:
            return {"error": f"Company '{company}' not found."}
        result = llm.ask(self._context(found), system=prompts.QUESTIONS_PROMPT, schema=schemas.Questions)
        return result.model_dump()



    # --- Tool 5: Next step ---

    @_safe
    def suggest_next_step(self, company: str, feedback: str) -> dict:
        """Suggest what to do after talking with a company: email, LinkedIn, Open Day or apply."""
        found = _find_company(company)
        if found is None:
            return {"error": f"Company '{company}' not found."}
        message = f"{self._context(found)}\nFeedback: {feedback}"
        result = llm.ask(message, system=prompts.NEXT_STEP_PROMPT, schema=schemas.NextStep)
        return result.model_dump()



    # --- Tool 6: Save feedback ---

    @_safe
    def save_feedback(self, company: str, feedback: str, confirmed: bool = False) -> dict:
        """Save what the student thought about a company.
        Set confirmed to True only after the student said yes."""
        found = _find_company(company)
        if found is None:
            return {"error": f"Company '{company}' not found."}
        key = ("feedback", found["name"])
        if not self._approved(key, feedback, confirmed):
            return {"needs_confirmation": "Save this feedback?", "company": found["name"], "feedback": feedback}
        saved = self._user().get("feedback", {})
        saved[found["name"]] = self.asked[key]  # exactly the text the student accepted
        store.save_user(self.user_id, {"feedback": saved})
        self.done.append(True)
        return {"saved": found["name"]}

    @_safe
    def get_feedback(self) -> dict:
        """Show the feedback the student saved."""
        return {"feedback": self._user().get("feedback", {})}

    @_safe
    def delete_feedback(self, company: str, confirmed: bool = False) -> dict:
        """Delete the saved feedback about one company.
        Set confirmed to True only after the student said yes."""
        saved = self._user().get("feedback", {})
        name = next((n for n in saved if n.lower() == company.lower()), None)
        if name is None:
            return {"note": f"There is no feedback for '{company}'."}
        if not self._approved(("delete_feedback", name), True, confirmed):
            return {"needs_confirmation": "Delete this feedback?", "company": name, "feedback": saved[name]}
        del saved[name]
        store.save_user(self.user_id, {"feedback": saved})
        self.done.append(True)
        return {"deleted": name}
    


# ----------------------------------------- Adicional Tools -------------------------------------------



def search_web(query: str) -> dict:
    """Search the web for recent information that the company tools don't have."""
    try:
        return {"answer": llm.search(query)}
    except Exception as error:
        print("search failed:", error)
        return {"error": "Web search is not available right now."}



# ----------------------------------------- Tools --------------------------------------------

# Complementary functions:

# 1. _load_companies()



# Tools

# 1. match_companies(field_of_study, interests)      -> DONE (read-only)
# 2. get_company_info(name)                          -> DONE , what the company does, roles, expectations, links (read-only)
# 3. save_profile(profile)                           -> stores the student profile in the session (writes)
# 4. build_schedule(companies, hours_available)      -> builds the schedule; asks the user first if it overwrites an existing one (writes)
# 5. generate_questions(company)                     -> questions to ask at the stand, from profile + company data (read-only)
# 6. suggest_next_step(company, feedback)            -> email / LinkedIn / Open Day / apply, as structured output (read-only)
#    save_feedback(company, feedback)                -> stores the student's feedback (writes)
# 7. remove_from_schedule(company)                   -> deletes; MUST ask the user first (writes)



# Adicional tools:

# 1. WebSearch



# LEFT OUT: sending interest counts to companies (matching stays on the student's side), push notifications.