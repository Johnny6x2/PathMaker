import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from functools import wraps

from pymongo.errors import PyMongoError

from pathmaker import config, llm, prompts, schemas, store


# ----------------------------------------- Complementary Functions -------------------------------------------



def _find_company(name):
    for c in store.load_companies():
        if c["name"].lower() == name.lower():
            return c
    return None

def _not_found(name):
        return {"error": f"Company '{name}' not found. Nothing was done. Call list_companies to see the valid names, then try again with the right one."}


# degree words at the start of a field of study: "BSc in Data Science" and "Data Science" must find the same companies
DEGREE = re.compile(r"^(?:(?:b\.?sc|m\.?sc|ph\.?d|b\.?a|m\.?a|(?:bachelor|master)(?:['’]?s)?(?: of (?:science|arts))?"
                    r"|undergraduate|postgraduate|licenciatura|mestrado|doutoramento|degree|student|studying|in|of|em|de)(?!\w)[\s.:,-]*)+")



# degrees that companies don't usually write in their data, with the areas that fit them
RELATED = {
    "information management": ["business intelligence", "dashboards"],
    "information systems": ["business intelligence", "databases", "data engineer"],
    "computer science": ["software", "cloud", "cybersecurity", "data engineer", "machine learning"],
    "economics": ["finance", "risk", "statistics"],
    "mathematics": ["statistics", "machine learning", "risk"],
    "artificial intelligence": ["machine learning", "deep learning", "nlp", "computer vision"],
    "geographic information systems": ["geospatial"]}

# Portuguese names and short forms, without accents, with the English name used in the company data
ENGLISH = {
    "ciencia de dados": "data science",
    "ciencias de dados": "data science",
    "gestao de informacao": "information management",
    "gestao da informacao": "information management",
    "sistemas de informacao": "information systems",
    "sistemas e tecnologias de informacao": "information systems",
    "sistemas de informacao geografica": "geographic information systems",
    "engenharia informatica": "computer science",
    "informatica": "computer science",
    "inteligencia artificial": "artificial intelligence",
    "aprendizagem automatica": "machine learning",
    "ciberseguranca": "cybersecurity",
    "estatistica": "statistics",
    "matematica": "mathematics",
    "economia": "economics",
    "financas": "finance",
    "ai": "artificial intelligence",
    "ia": "artificial intelligence",
    "ml": "machine learning",
    "bi": "business intelligence",
    "gis": "geographic information systems"}


def _english(text):
    """The English name of a Portuguese area or a short form. Anything else comes back unchanged."""
    plain = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return ENGLISH.get(plain.strip(" ."), text)



def _points(text, wanted):
    """1 if the company text has what the student wants, 0.5 if it only has a related area, 0 if nothing. Both in lower case."""
    if re.search(rf"(?<!\w){re.escape(wanted)}s?(?!\w)", text):
        return 1
    subject = _english(DEGREE.sub("", wanted))
    # "data science and marketing" are two subjects, and one of them is enough
    parts = [_english(part.strip()) for part in re.split(r"\s(?:and|e)\s|[,&/]", subject)]
    if any(re.search(rf"(?<!\w){re.escape(part)}s?(?!\w)", text) for part in parts if part):  # without "if part", an empty text would match every company
        return 1
    related = [area for part in parts for area in RELATED.get(part, [])]
    return 0.5 if any(re.search(rf"(?<!\w){re.escape(area)}", text) for area in related) else 0



def _time(text):
    # students write "10h30" or "10h", but python only understands "10:30"
    text = text.strip().lower().replace("h", ":")
    if text.endswith(":"):
        text += "00"
    if text == "24:00":  # python has no 24:00
        text = "23:59"
    return datetime.strptime(text, "%H:%M")



def _safe(tool):
    """If a tool fails, the model gets an error message instead of the whole reply crashing."""
    @wraps(tool)  # keeps the name, arguments and docstring the model reads
    def wrapper(*args, **kwargs):
        try:
            return tool(*args, **kwargs)
        except Exception as error:
            print(f"{tool.__name__} failed:", type(error).__name__)  # never the message: it can repeat what a student wrote
            return {"error": "This is not available right now."}
    return wrapper



# ----------------------------------------- Companies Tools -------------------------------------------



def match_companies(field_of_study: str = "", interests: list[str] = []) -> dict:
    """Find career fair companies that fit the student's field of study and interests.
    Always pass full English terms: "Data Science", not "Ciência de Dados"; "Artificial Intelligence", not "AI"."""
    try:
        companies = store.load_companies()
    except (PyMongoError, RuntimeError):
        return {"error": "Company data is not available right now."}
    wanted = [w.lower() for w in [field_of_study] + interests if w]
    results = []
    for c in companies:
        text = (c["field"] + " " + " ".join(c["roles"]) + " " + " ".join(c["keywords"])).lower()
        score = sum(_points(text, w) for w in wanted)
        if score > 0:
            results.append({"name": c["name"], "roles": c["roles"], "score": score})
    if not results:
        return {"error": "No companies match. Ask the student for more details."}
    results.sort(key=lambda r: r["score"], reverse=True)
    return {"matches": results[:3]}



def get_company_info(name: str) -> dict:
    """Get details about one company: what it does, open roles, LinkedIn page and Open Day date."""
    try:
        companies = store.load_companies()
    except (PyMongoError, RuntimeError):
        return {"error": "Company data is not available right now."}
    for c in companies:
        if c["name"].lower() == name.lower():
            return c
    return _not_found(name)



def list_companies() -> dict:
    """List every company at the career fair, with its roles."""
    try:
        return {"companies": [{"name": c["name"], "roles": c["roles"]} for c in store.load_companies()]}
    except (PyMongoError, RuntimeError):
        return {"error": "Company data is not available right now."}



# ----------------------------------------- Student Tools -------------------------------------------

# the message must START with a yes: "yes for DataCorp, no for HealthAI" counts, "no, keep it" doesn't
YES = re.compile(r"\s*(?:yes|yep|yeah|y|sim|ok|okay|sure|confirm|go ahead|save it|that['’]?s right)\b", re.I)
# a message that is ONLY a yes, such as "Yes.", "yes please" or "Sim!": the student can say it twice in a row
ONLY_YES = re.compile(r"\s*(?:yes|yep|yeah|y|sim|ok|okay|sure|confirm|go ahead|save it|that['’]?s right|yes,? delete all my data)"
                      r"(?:,? (?:please|thanks|thank you|por favor|save it|go ahead))?[\s.!]*", re.I)
NOT_A_YES = {"needs_confirmation": "Nothing was changed: the student's latest message is not a clear yes. "
                                   "If they said no, call reject. Otherwise ask them to answer yes or no."}

class StudentTools:
    def __init__(self, user_id):
        self.user_id = user_id
        self.pending = {}  # changes proposed in this message
        self.asked = {}  # changes proposed in the previous message, which the student can now accept
        self.done = []
        self.warnings = {}  # company -> correction shown under its feedback
        self.repeated = False
        self.message = ""  # the student's latest message
        self.deleted = {}  # numbers deleted in this message, for each list of next steps or questions
        self.deleted_before = {}  # the same for the proposal that is waiting

    def new_message(self):
        self.renumber()
        self.asked, self.pending = self.pending, {}
        self.deleted_before = {key: numbers for key, numbers in {**self.deleted_before, **self.deleted}.items() if key in self.asked}
        self.deleted = {}
        self.done = []

    def undo_message(self):
        """The answer failed, so the student only saw an error. What they were asked before still waits for their yes,
        and what was proposed in the failed answer is forgotten, because they never saw it."""
        self.asked, self.pending = {}, self.asked
        self.deleted = {}
        self.done = []

    def said_yes(self):
        """Checked in code, so the model can't turn a no into a yes."""
        return bool(YES.match(self.message)) and not self.repeated

    def _approved(self, key, value, confirmed):
        # the change must have been proposed one message before, and the student must have said yes
        if confirmed and key in self.asked and self.said_yes():
            return True
        self.pending[key] = value
        return False

    def all(self):
        return [self.get_schedule, self.build_schedule, self.add_to_schedule, self.remove_from_schedule,
            self.confirm_schedule, self.generate_questions, self.suggest_next_step, self.save_feedback,
            self.get_feedback, self.delete_feedback, self.adjust_schedule, self.reject, self.reorder_schedule, self.swap_visits,
            self.suggest_steps, self.get_next_steps, self.add_next_steps, self.update_next_step, self.delete_next_steps, self.confirm_next_steps, self.reorder_next_steps,
            self.get_questions, self.add_questions, self.update_question, self.delete_questions, self.confirm_questions]
    
    def _user(self):
        return store.load_user(self.user_id) or {}

    def _context(self, company):
        return (f"Today is {date.today():%A, %Y-%m-%d}.\n"
                f"Student profile: {json.dumps(self._user().get('profile', {}))}\n"
                f"Company: {json.dumps(company, default=str)}")

    def reject(self, kind: str, company: str = "") -> dict:
        """Drop a waiting change the student said no to.
        kind: feedback, delete_feedback, schedule, steps, questions, availability, cv or delete_data. Empty company means all of that kind."""
        kind = {"next_steps": "steps", "next_step": "steps", "step": "steps", "question": "questions"}.get(kind.strip().lower(), kind.strip().lower())
        if kind == "schedule" and company:
            return {"error": "Nothing was dropped. To drop one visit use remove_from_schedule. To drop the whole proposal, leave company empty."}
        by_company = kind in ("feedback", "delete_feedback", "questions")
        dropped = [key for key in self.asked if key[0] == kind and (not by_company or company.lower() in key[1].lower())]
        if not dropped:
            return {"error": f"Nothing was dropped. These are waiting: {sorted({key[0] for key in self.asked}) or 'none'}."}
        for key in dropped:
            del self.asked[key]
        return {"dropped": kind}

    def keep_unanswered(self):
        for key, value in self.asked.items():
            if key[0] != "delete_data":  # only the very next message can accept it, so a later yes never deletes everything
                self.pending.setdefault(key, value)

    # --- Numbers of the questions and next steps ---
    # While the assistant answers, every item keeps the number the student saw: in "delete 2 and 3", 3 is still the same
    # item after 2 is gone. renumber() makes them 1, 2, 3... again just before the list is shown.

    def renumber(self):
        for key, items in self.pending.items():
            if key[0] in ("steps", "questions"):
                self.pending[key] = [{**item, "id": number} for number, item in enumerate(items, 1)]

    def _number_new(self, items, before):
        """Gives the new items (id 0) the next free numbers."""
        free = max((item["id"] for item in before + items), default=0)
        numbered = []
        for item in items:
            if not item["id"]:
                free += 1
                item = {**item, "id": free}
            numbered.append(item)
        return numbered

    def _delete(self, key, items, numbers):
        """The list without those numbers, or an error for the model. After "yes, and also add X" Gemini often repeats
        the "delete 2 and 3" of the message before, but those numbers now belong to other items. So a number that was just
        deleted is only accepted if the student writes it again."""
        repeated = set(numbers) & self.deleted_before.get(key, set())
        if any(not re.search(rf"\b{number}\b", self.message) for number in repeated):
            return None, {"error": "Nothing was deleted: that deletion was already done in the change before, and those numbers are now other items. "
                                   "Don't try again. Only if the student's latest message asks to delete something else, ask them for its number."}
        left = [item for item in items if item["id"] not in numbers]
        if len(left) == len(items):
            return None, {"error": "None of those numbers are in the list."}
        self.deleted[key] = self.deleted.get(key, set()) | set(numbers)
        return left, None

    def _index(self, items, position):
        """Where to insert so the new item goes just before number `position`. 0 or a number after the last one = at the end."""
        if position <= 0:
            return len(items)
        ids = [item["id"] for item in items]
        if position in ids:
            return ids.index(position)
        return max((i + 1 for i, number in enumerate(ids) if number < position), default=0)

    def _status(self, status, yes, no):
        """True, False, or None if the word is not clear."""
        word = status.strip().lower()
        return True if word in yes else False if word in no else None

    def _confirm(self, key, save):
        """Saves what the student accepted. If saving fails it keeps waiting. Something new, proposed in this same message
        ("yes, and also add X"), keeps waiting for its own yes."""
        value = self.asked[key]
        save(value)
        del self.asked[key]
        if self.pending.get(key) == value:
            del self.pending[key]
        self.done.append(True)



    # --- Tool 3: Schedule ---

    def _plan(self, names, windows=None):
        """Puts the companies, in order, inside the student's free time. Returns (schedule, did_not_fit).
        windows = the free times to use; if not given, the saved availability."""
        if windows is None:
            windows = self._user().get("profile", {}).get("availability", [])
        schedule, waiting = [], list(names)
        visit = timedelta(minutes=config.VISIT_MINUTES)
        for window in sorted(windows, key=lambda w: _time(w["start"])):
            time = _time(window["start"])
            end = _time(window["end"])
            while waiting and time + visit <= end:
                schedule.append({"company": waiting.pop(0), "start": f"{time:%H:%M}", "end": f"{time + visit:%H:%M}"})
                time += visit
        return schedule, waiting

    def _draft(self):
        """The saved schedule plus the changes already proposed in this message, so they stack."""
        return self.pending.get(("schedule",), self.asked.get(("schedule",), self._user().get("schedule", [])))

    def _save_schedule(self, new):
        """Only proposes. confirm_schedule saves it after the student says yes."""
        old = self._user().get("schedule", [])
        if new == old:
            self.pending.pop(("schedule",), None)
            self.asked.pop(("schedule",), None)
            self.done.append(True)
            return {"saved_schedule": new}
        self.pending[("schedule",)] = new
        return {"needs_confirmation": "Save this schedule?", "current": old, "new": new}

    @_safe
    def confirm_schedule(self) -> dict:
        """Save the schedule proposed in your previous reply. Call only after the student said yes."""
        new = self.asked.get(("schedule",))
        if new is None:
            return {"note": "There is no schedule waiting."}
        if not self.said_yes():
            return NOT_A_YES
        self._confirm(("schedule",), lambda visits: store.save_user(self.user_id, {"schedule": visits}))
        return {"saved_schedule": new}

    @_safe
    def get_schedule(self) -> dict:
        """Show the student's saved schedule."""
        return {"schedule": self._user().get("schedule", [])}

    @_safe
    def build_schedule(self, companies: list[str]) -> dict:
        """Build a whole new schedule, replacing the old one. To add or move one company, use add_to_schedule."""
        names = []
        for name in companies:
            found = _find_company(name)
            if found is None:
                return _not_found(name)
            if found["name"] not in names:
                names.append(found["name"])
        schedule, waiting = self._plan(names)
        if not schedule:
            return {"error": "No visit fits. Ask the student when they are free."}
        return {**self._save_schedule(schedule), "did_not_fit": waiting}
    
    @_safe
    def add_to_schedule(self, company: str, start: str = "", replace: bool = False) -> dict:
        """Add one company, or move it, without changing the other visits.
        start is HH:MM; leave it empty for the next free time. Set replace to True only if the student
        wants to take that time from another company."""
        found = _find_company(company)
        if not self._user().get("profile", {}).get("availability"):
            return {"error": "Availability unknown. Ask the student when they are free. Do not offer to save."}
        if found is None:
            return _not_found(company)
        others = [v for v in self._draft() if v["company"] != found["name"]]

        def clashes(slot):
            return [v for v in others if slot["start"] < v["end"] and slot["end"] > v["start"]]

        slots, _ = self._plan([found["name"]] * 100)  # every possible visit in the free time
        free = [slot for slot in slots if not clashes(slot)]
        if start:
            try:
                begin = _time(start)
            except ValueError:
                return {"error": "That time is not clear. Ask the student for a time like 10:30."}
            end = begin + timedelta(minutes=config.VISIT_MINUTES)
            slot = {"company": found["name"], "start": f"{begin:%H:%M}", "end": f"{end:%H:%M}"}
            if not self._is_free(begin, end):
                return {"error": "The student is not free at that time. Nothing changed. "
                 "Don't try another time: tell them and ask which one they want."}
            if clashes(slot) and not replace:
                return {"error": "That time is taken. Ask: replace it, or use the next free time?",
                        "taken_by": clashes(slot), "next_free": free[0]["start"] if free else None}
        elif free:
            slot = free[0]
        else:
            return {"error": "There is no free time left for another visit."}
        new = [v for v in others if v not in clashes(slot)] + [slot]
        return self._save_schedule(sorted(new, key=lambda v: v["start"]))

    @_safe
    def reorder_schedule(self, companies: list[str]) -> dict:
        """Change the order of visits already saved or proposed, for requests like "X after Y" or "X before Y". To swap two visits, use swap_visits.
        companies: the visits to reorder, in the order the student wants. They share the times they already have."""
        draft = sorted(self._draft(), key=lambda v: v["start"])
        known = {v["company"].lower(): v["company"] for v in draft}
        missing = [c for c in companies if c.lower() not in known]
        if missing:
            return {"error": f"Not in the schedule yet: {', '.join(missing)}. Use add_to_schedule first."}
        names = list(dict.fromkeys(known[c.lower()] for c in companies))
        order = iter(names)
        new = [{**v, "company": next(order)} if v["company"] in names else v for v in draft]
        return self._save_schedule(new)

    @_safe
    def swap_visits(self, first: str, second: str) -> dict:
        """Swap the times of two visits, for requests like "swap X and Y" or "change X with Y".
        Call once for each pair."""
        draft = sorted(self._draft(), key=lambda v: v["start"])
        known = {v["company"].lower(): v["company"] for v in draft}
        a, b = known.get(first.lower()), known.get(second.lower())
        if not a or not b:
            return {"error": "Both companies must already be in the schedule."}
        swapped = {a: b, b: a}
        new = [{**v, "company": swapped.get(v["company"], v["company"])} for v in draft]
        return self._save_schedule(new)

    @_safe
    def remove_from_schedule(self, company: str) -> dict:
        """Remove one company from the schedule."""
        old = self._draft()
        new = [v for v in old if v["company"].lower() != company.lower()]
        if new == old:
            return {"note": f"'{company}' is not in the schedule."}
        return self._save_schedule(new)



    def _is_free(self, start, end):
        windows = self._user().get("profile", {}).get("availability", [])
        return any(_time(w["start"]) <= start and end <= _time(w["end"]) for w in windows)

    def _fits(self, visit):
        return self._is_free(_time(visit["start"]), _time(visit["end"]))



    @_safe
    def adjust_schedule(self) -> dict:
        """Move or remove visits that no longer fit the student's availability."""
        old = self._draft()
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
        return {**self._save_schedule(new), "affected": affected, "removed": removed}

    def reschedule(self, windows, old):
        """The schedule with these free times. Returns (new, affected). Saves nothing."""
        def fits(v):
            return any(_time(w["start"]) <= _time(v["start"]) and _time(v["end"]) <= _time(w["end"])
                    for w in windows)

        new = [v for v in old if fits(v)]
        affected = [v for v in old if v not in new]
        slots, _ = self._plan(["?"] * 100, windows)
        for visit in affected:
            slot = next((s for s in slots if not any(
                s["start"] < v["end"] and s["end"] > v["start"] for v in new)), None)
            if slot:
                new.append({**slot, "company": visit["company"]})
        return sorted(new, key=lambda v: v["start"]), affected

    # --- Tool 4: Questions ---

    @_safe
    def generate_questions(self, company: str) -> dict:
        """Write questions the student can ask at a company's stand."""
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        result = llm.ask(self._context(found), system=prompts.QUESTIONS_PROMPT, schema=schemas.Questions)
        asked_for = re.search(r"quest|pergunt", self.message, re.I)
        if not asked_for or self._questions(found["name"]):
            return result.model_dump()
        return self.add_questions(found["name"], result.questions)

        # --- Questions and answers ---

    def _questions(self, company):
        """The saved questions of one company plus the changes still waiting."""
        key = ("questions", company)
        saved = self._user().get("questions", {}).get(company, [])
        return self.pending.get(key, self.asked.get(key, saved))

    def _propose_questions(self, company, new):
        key = ("questions", company)
        new = self._number_new(new, self.asked.get(key, self._user().get("questions", {}).get(company, [])))
        self.pending[key] = new
        return {"needs_confirmation": "Save these questions?", "company": company, "new": new}

    @_safe
    def get_questions(self, company: str = "") -> dict:
        """Show saved questions and answers. Empty company means all companies."""
        saved = self._user().get("questions", {})
        if not company:
            return {"questions": saved}
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        return {"questions": {found["name"]: saved.get(found["name"], [])}}

    @_safe
    def add_questions(self, company: str, texts: list[str], position: int = 0, more: bool = False) -> dict:
        """Propose adding questions for one company. position: number the first new one gets, 0 adds at the end.
        more: True only if the student's latest message asks for more questions or gives their own."""
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        questions = self._questions(found["name"])
        if questions and not more:
            return {"note": "This company already has questions, so nothing was added.", "questions": questions}
        if len(questions) + len(texts) > 20:
            return {"error": f"The limit is 20 questions per company and there are {len(questions)}. Nothing was added."}
        added = [{"id": 0, "question": t, "answer": None, "asked": False} for t in texts]
        index = self._index(questions, position)
        return self._propose_questions(found["name"], questions[:index] + added + questions[index:])

    @_safe
    def update_question(self, company: str, question_id: int, text: str = "", answer: str = "", status: str = "") -> dict:
        """Propose a change to one question. text: new wording. answer: what the company said.
        status: "asked" or "not asked"."""
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        questions = [dict(q) for q in self._questions(found["name"])]
        question = next((q for q in questions if q["id"] == question_id), None)
        if question is None:
            return {"error": "There is no question with that number."}
        if text:
            question["question"] = text
        if answer:
            question["answer"] = answer
            question["asked"] = True
        if status:
            asked = self._status(status, ("asked", "done", "answered", "yes"), ("not asked", "not done", "unasked", "to do", "no"))
            if asked is None:
                return {"error": 'Nothing was changed. status must be "asked" or "not asked".'}
            question["asked"] = asked
        return self._propose_questions(found["name"], questions)

    @_safe
    def delete_questions(self, company: str, question_ids: list[int]) -> dict:
        """Propose deleting questions of one company. question_ids: the numbers the student saw, they don't change while you answer."""
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        questions = self._questions(found["name"])
        new, error = self._delete(("questions", found["name"]), questions, question_ids)
        if error:
            return error
        return self._propose_questions(found["name"], new)

    @_safe
    def confirm_questions(self, company: str = "") -> dict:
        """Save the question changes proposed in your previous reply. Call only after a yes.
        Empty company saves all of them."""
        keys = [k for k in self.asked if k[0] == "questions" and company.lower() in k[1].lower()]
        if not keys:
            return {"note": "There is no question change waiting."}
        if not self.said_yes():
            return NOT_A_YES
        saved = self._user().get("questions", {})
        for key in keys:
            saved[key[1]] = self.asked[key]
            self._confirm(key, lambda _: store.save_user(self.user_id, {"questions": saved}))
        return {"saved": [k[1] for k in keys]}



    # --- Tools 5: Next step ---

    @_safe
    def suggest_next_step(self, company: str, feedback: str) -> dict:
        """Suggest what to do after talking with a company: one to three steps."""
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        message = f"{self._context(found)}\nFeedback: {feedback}"
        result = llm.ask(message, system=prompts.NEXT_STEP_PROMPT, schema=schemas.NextSteps)
        return result.model_dump()

    def _steps(self):
        """The saved list plus the changes still waiting, so they stack."""
        key = ("steps",)
        return self.pending.get(key, self.asked.get(key, self._user().get("next_steps", [])))

    @_safe
    def suggest_steps(self, texts: list[str]) -> dict:
        """Propose what the student can do now. texts: 3 to 5 short actions, in order. Replaces your earlier suggestions."""
        steps = self._steps()
        # the student's own steps and done ones stay, old suggestions that are not done are replaced
        kept = [s for s in steps if s["done"] or not s.get("auto")]
        seen = {s["text"].lower() for s in kept}
        added = [{"id": 0, "text": t, "done": False, "auto": True} for t in texts if t.lower() not in seen]
        return self._propose_steps((kept + added)[:20])

    @_safe
    def get_next_steps(self) -> dict:
        """Show the student's saved next steps, with their ids and whether each is done."""
        return {"next_steps": self._user().get("next_steps", [])}


    @_safe
    def update_next_step(self, step_id: int, text: str = "", status: str = "") -> dict:
        """Propose a change to one next step. text: the new wording. status: "done" or "not done"."""
        steps = [dict(s) for s in self._steps()]
        step = next((s for s in steps if s["id"] == step_id), None)
        if step is None:
            return {"error": "There is no next step with that id."}
        if text:
            step["text"] = text
        if status:
            done = self._status(status, ("done", "completed", "complete", "finished", "yes"),
                                ("not done", "undone", "to do", "todo", "not completed", "incomplete", "pending", "no"))
            if done is None:
                return {"error": 'Nothing was changed. status must be "done" or "not done".'}
            step["done"] = done
        return self._propose_steps(steps)

    @_safe
    def delete_next_steps(self, step_ids: list[int]) -> dict:
        """Propose deleting next steps. step_ids: the numbers the student saw, they don't change while you answer."""
        steps = self._steps()
        new, error = self._delete(("steps",), steps, step_ids)
        if error:
            return error
        return self._propose_steps(new)

    @_safe
    def confirm_next_steps(self) -> dict:
        """Save the next steps list proposed in your previous reply. Call only after the student said yes."""
        new = self.asked.get(("steps",))
        if new is None:
            return {"note": "There is no next steps change waiting."}
        if not self.said_yes():
            return NOT_A_YES
        self._confirm(("steps",), lambda steps: store.save_user(self.user_id, {"next_steps": steps}))
        return {"saved_next_steps": new}

    def _propose_steps(self, new):
        new = self._number_new(new, self.asked.get(("steps",), self._user().get("next_steps", [])))
        self.pending[("steps",)] = new
        return {"needs_confirmation": "Save this list of next steps?", "new": new}

    @_safe
    def add_next_steps(self, texts: list[str], position: int = 0) -> dict:
        """Propose adding items to the next steps list. texts: one short action each.
        position: the number the first new item should get, for "before step 2" pass 2. 0 adds at the end."""
        steps = self._steps()
        if len(steps) + len(texts) > 20:
            return {"error": f"The limit is 20 next steps and there are {len(steps)}. Nothing was added."}
        seen = {s["text"].lower() for s in steps}
        added = [{"id": 0, "text": t, "done": False} for t in texts if t.lower() not in seen]
        if not added:
            return {"note": "These steps are already in the list.", "next_steps": steps}
        index = self._index(steps, position)
        return self._propose_steps(steps[:index] + added + steps[index:])

    @_safe
    def reorder_next_steps(self, step_ids: list[int]) -> dict:
        """Propose a new order for the next steps. step_ids: every current id, in the new order."""
        steps = {s["id"]: s for s in self._steps()}
        if sorted(step_ids) != sorted(steps):
            return {"error": "Pass every current id exactly once."}
        return self._propose_steps([steps[i] for i in step_ids])
    # --- Tool 6: Save feedback ---

    @_safe
    def save_feedback(self, company: str, feedback: str, warning: str = "", confirmed: bool = False) -> dict:
        """Save what the student thought about one company.
        feedback must name only this company: for "I like A and B", pass "I like A" for A.
        warning is a short correction if the feedback has a wrong fact, otherwise empty.
        Set confirmed to True only after the student said yes."""
        found = _find_company(company)
        if found is None:
            return _not_found(company)
        key = ("feedback", found["name"])
        self.warnings[found["name"]] = warning.strip()
        if not self._approved(key, feedback, confirmed):
            return {"waiting_for_yes": "The app shows this text and asks yes/no. Don't write either yourself.",
                    "company": found["name"]}
        saved = self._user().get("feedback", {})
        saved[found["name"]] = self.asked[key]  # exactly the text the student accepted
        store.save_user(self.user_id, {"feedback": saved})
        del self.asked[key]  # only after saving: if the database fails, their yes can be tried again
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
        self.asked.pop(("delete_feedback", name), None)
        self.done.append(True)
        return {"deleted": name}

    def feedback_summary(self) -> str:
        """One summary of all the feedback waiting for a yes."""
        blocks = []
        for key, text in self.pending.items():
            if key[0] != "feedback":
                continue
            quoted = text.replace("\n", "\n> ")
            block = f"**{key[1]}**\n> {quoted}"
            if self.warnings.get(key[1]):
                block += f"\n\n Attention: {self.warnings[key[1]]}"
            blocks.append(block)
        if not blocks:
            return ""
        return ("Here is what I can save:\n\n" + "\n\n".join(blocks) +
                '\n\nShould I save it? (yes/no), you can also change something if you like')
        


# ----------------------------------------- Tools --------------------------------------------

# Every tool is explained in docs/TOOLS.md.
