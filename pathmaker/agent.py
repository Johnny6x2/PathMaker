from pathmaker import documents, llm, prompts, schemas, store, tools, tracing
import logging
import re
from difflib import get_close_matches
from datetime import date

log = logging.getLogger(__name__)

NOTHING_HEARD = "I couldn't hear anything in that recording. Please try again or type your message."

def clean_time(time):
    """Turns "9", "9h", "9h30" or "9:00" into HH:MM."""
    hours, _, minutes = time.strip().lower().replace("h", ":").partition(":")
    return f"{int(hours):02d}:{int(minutes or 0):02d}"


def merge_windows(windows):
    for w in windows:
        w.start, w.end = clean_time(w.start), clean_time(w.end)
        if len(w.start) != 5 or len(w.end) != 5:
            raise ValueError("not a real time window")
        if not ("00:00" <= w.start < w.end <= "24:00" and w.start[3:] < "60" and w.end[3:] < "60"):
            raise ValueError("not a real time window")
    merged = []
    for w in sorted(windows, key=lambda w: w.start):
        if merged and w.start <= merged[-1].end:  # overlaps or touches the previous one
            merged[-1].end = max(merged[-1].end, w.end)
        else:
            merged.append(w)
    return merged



class Agent:
    def __init__(self, user_id, conversation_id):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.messages = store.load_conversation(user_id, conversation_id)
        user = store.load_user(user_id) or {}
        self.profile = schemas.StudentProfile(**user.get("profile", {}))
        self.cv = schemas.StudentCV(**user["cv"]) if "cv" in user else None
        self.new_cv = None  # CV waiting for the student to say it is right
        self.show_cv = False  # True = this answer must end with the details of new_cv
        self.student_tools = tools.StudentTools(user_id)
        self.new_availability = None  # waiting for a yes
        self.outcome = "answer"  # how the last message ended, for the trace
        self.tools = [tools.match_companies, tools.get_company_info, tools.list_companies, 
                      self.search_files, self.save_cv, self.correct_cv, self.confirm_availability, self.delete_my_data,*self.student_tools.all()]           

    def transcribe(self, voice):
        """Turns a voice message into text, so it is handled like a typed one (profile, yes or no). Empty if nobody speaks."""
        heard = llm.ask(prompts.TRANSCRIPT_PROMPT, schema=schemas.Transcript, file=voice)
        return heard.text.strip() if heard else ""
    
    ### 1. Student Profile

    def update_profile(self, user_message):
        old = self.profile.availability
        message = f"Current profile: {self.profile.model_dump_json()}\nStudent message: {user_message}"
        new = llm.ask(message, system=prompts.PROFILE_EXTRACTION_PROMPT, schema=schemas.StudentProfile) or self.profile
        try:
            new.availability = merge_windows(new.availability)
        except ValueError:  # a time that can't be read, such as "morning"
            new.availability = old
        self.new_availability = None
        if new.availability != old:
            self.new_availability = new.availability
            new.availability = old  # keep the old one until the yes

        real = {c["name"].lower().replace(" ", ""): c["name"] for c in store.load_companies()}
        def company(item):  # the real company name, or None if it is not a company at the fair
            found = get_close_matches(item.lower().replace(" ", ""), real, n=1, cutoff=0.9)
            return real[found[0]] if found else None
        new.companies_of_interest = list(dict.fromkeys(filter(None, map(company, new.companies_of_interest))))
        interests = {}
        for item in new.interests:
            if not company(item):
                interests.setdefault(item.strip().lower(), item.strip())
        new.interests = list(interests.values())
        self.profile = new
        store.save_user(self.user_id, {"profile": self.profile.model_dump()})

    def confirm_availability(self) -> dict:
        """Save the availability change you asked about in your previous reply. Call only after the student said yes."""
        waiting, asked = self.student_tools.pending, self.student_tools.asked
        windows = asked.get(("availability",))
        if windows is None:
            return {"note": "There is no availability change waiting."}
        if not self.student_tools.said_yes():
            return tools.NOT_A_YES
        self.profile.availability = [schemas.TimeWindow(**w) for w in windows]
        store.save_user(self.user_id, {"profile": self.profile.model_dump()})
        new, affected = self.student_tools.reschedule(windows, self.student_tools._user().get("schedule", []))
        if affected:
            store.save_user(self.user_id, {"schedule": new})
        del asked[("availability",)]
        self.student_tools.done.append(True)
        result = {"saved_availability": windows, "saved_schedule": new}

        # a schedule that was only proposed can have visits outside the new times: move them and ask again
        proposal = waiting.get(("schedule",), asked.get(("schedule",)))
        if proposal:
            fitted, moved = self.student_tools.reschedule(windows, proposal)
            if moved:
                asked.pop(("schedule",), None)
                waiting.pop(("schedule",), None)
                if fitted != new:
                    waiting[("schedule",)] = fitted
                    result["schedule_needs_confirmation"] = fitted
        return result

    def _hours(self, windows):
        return ", ".join(f"{w.start}–{w.end}" for w in windows) or "none"

    

    ### 2. Files

    def check_cv(self, file):  # if the file is a CV, the student sees what was read before it is saved
        cv = documents.read_cv(file)
        if cv:
            self.new_cv = cv
            self.show_cv = True

    def _cv_key(self):  # the details are part of the key, so a yes only counts for exactly what was shown
        return ("cv", self.new_cv.model_dump_json())

    def _cv_question(self):
        # only here, when the student really sees the details, the next message can accept them
        self.student_tools.pending[self._cv_key()] = True
        replaces = " This will replace the CV you already have saved." if self.cv else ""
        return (f"\n\n**This is what I read from your CV:**\n\n{documents.describe_cv(self.new_cv)}\n\n"
                f"Is this right?{replaces} Answer yes to save it, no to leave it, or tell me what to correct.")

    def confirm_cv(self, corrected=None):
        """Saves the CV that is waiting. The chat uses it after a yes, and a Save button in app.py can call it directly.
        corrected = a StudentCV with the student's changes, if they edited the details in a form."""
        cv = corrected or self.new_cv
        if cv is None:
            raise ValueError("There is no CV waiting to be confirmed.")
        # save first: if the database fails, the CV keeps waiting and they can try again
        store.save_user(self.user_id, {"cv": cv.model_dump()})
        self.cv, self.new_cv, self.show_cv = cv, None, False

    def discard_cv(self):
        """Forgets the CV that is waiting, for a Discard button. The CV saved before (if there is one) stays."""
        self.new_cv, self.show_cv = None, False

    @tools._safe
    def save_cv(self, confirmed: bool = False) -> dict:
        """Save the CV the student just checked.
        Set confirmed to True only after the student said yes."""
        if self.new_cv is None:
            return {"note": "There is no new CV waiting."}
        if not (confirmed and self.student_tools.said_yes() and self._cv_key() in self.student_tools.asked):
            self.show_cv = True
            return {"needs_confirmation": "Not saved yet. The details and the yes or no question are added after your answer. "
                                          "Don't list the details and don't ask if they are right."}
        key = self._cv_key()
        self.confirm_cv()
        self.student_tools.asked.pop(key, None)
        self.student_tools.done.append(True)
        return {"saved": "CV"}

    @tools._safe
    def correct_cv(self, correction: str) -> dict:
        """Correct, add or remove something in the student's CV details. correction is what the student asked to change."""
        current = self.new_cv or self.cv
        if current is None:
            return {"error": "There is no CV yet. Ask the student to upload it."}
        corrected = documents.correct_cv(current, correction)
        if corrected is None:
            return {"error": "The correction did not work. Ask the student to say it again."}
        self.new_cv = corrected
        self.show_cv = True
        return {"needs_confirmation": "Not saved yet. The corrected details and the yes or no question are added after your answer. "
                                      "Answer only: Here is the corrected version. Don't say you added or updated anything, don't list the details and don't ask if they are right."}

    def _delete_details(self):
        """Everything delete_my_data would remove, read from the database."""
        user = store.load_user(self.user_id) or {}
        lines = []
        for prefix, part in (("", user.get("profile", {})), ("CV ", user.get("cv", {}))):
            for name, value in part.items():
                if not value:
                    continue
                if name == "availability":
                    value = [f"{w['start']}–{w['end']}" for w in value]
                if isinstance(value, list):
                    value = ", ".join(value)
                lines.append(f"{prefix}{name.replace('_', ' ')}: {value}")
        for visit in user.get("schedule", []):
            lines.append(f"Visit: {visit['company']} {visit['start']}–{visit['end']}")
        for company, text in user.get("feedback", {}).items():
            lines.append(f"Feedback on {company}: {' '.join(text.split())}")
        for step in user.get("next_steps", []):
            lines.append(f"Next step: {step['text']}")
        for company, questions in user.get("questions", {}).items():
            for q in questions:
                lines.append(f"Question for {company}: {q['question']} (answer: {q['answer'] or 'none'})")
        return lines

    @tools._safe
    def delete_my_data(self, confirmed: bool = False) -> dict:
        """Delete ALL the student's saved details: profile, CV, schedule, feedback, next steps and questions. Only if they clearly ask to delete all their information, never for "delete that". Set confirmed to True only after they said yes."""
        said_yes = bool(re.fullmatch(r"\s*yes,? delete all my data[\s.!]*", self.student_tools.message, re.I))
        if not self.student_tools._approved(("delete_data",), True, confirmed and said_yes):
            return {"needs_confirmation": "Not deleted yet. The app lists what will be deleted and how to confirm after your answer. "
                              "Don't list it, and don't ask yes or no."}
        store.clear_user(self.user_id)
        self.profile, self.cv, self.new_cv = schemas.StudentProfile(), None, None
        self.new_availability, self.show_cv = None, False
        self.student_tools.asked.clear()
        self.student_tools.pending.clear()
        self.student_tools.done.append(True)
        return {"deleted": "profile, CV, schedule, feedback, next steps and questions", "kept": "past chats and uploaded files"}

    def save_file(self, file):  # saves the file and returns a summary of it
        store.save_file(self.user_id, self.conversation_id, file)
        return llm.ask(prompts.FILE_SUMMARY_PROMPT, system=prompts.FILE_RULE_PROMPT, file=file)

    def search_files(self, question: str) -> dict:
        """Read the student's uploaded files again to answer a question the summaries don't cover."""
        saved = store.load_files(self.user_id, self.conversation_id)
        return {"answers": [llm.ask(question, system=prompts.FILE_RULE_PROMPT, file=(f["data"], f["mime_type"])) for f in saved]}


    ### 3. Conversation
  
    def handle(self, message, files=(), voice=None, on_message=None):
        """One message from the student, from start to answer. This is the only method the interface calls to get an answer.
        on_message receives the final text of the message, so the page can show what was understood from a recording."""
        with tracing.agent_turn(message, self.conversation_id) as turn:
            message = message or (prompts.FILES_ONLY_MESSAGE if files else "")
            if voice:  # the recording becomes text, so it is handled like a typed message
                message = f"{message} {self.transcribe(voice)}".strip()
            if on_message:
                on_message(message)
            if message:
                try:
                    self.update_profile(message)
                except Exception as error:
                    # the profile only helps the next answers, so if it fails this answer must still arrive
                    log.warning("The profile could not be updated this time: %s", type(error).__name__)
                answer = self.reply(message, files)
            else:
                answer, self.outcome = NOTHING_HEARD, "answer"
            tracing.end_turn(turn, answer, self.outcome)
        return answer

    def reply(self, user_message, files=()):
        self.student_tools.new_message()
        previous = next((m["text"] for m in reversed(self.messages) if m["role"] == "user"), "")
        latest = user_message.strip().lower()
        self.student_tools.repeated = latest == previous.strip().lower() and not tools.ONLY_YES.fullmatch(latest)
        try:
            return self._answer(user_message, files)
        except Exception:  # app.py shows an error, so the student can say yes again
            self.student_tools.undo_message()
            self.new_availability = None
            raise

    def _answer(self, user_message, files):
        self.show_cv = False
        note = ""
        for file in files:
            self.check_cv(file)
            note += f" [attached file: {self.save_file(file)}]"
        self.student_tools.message = user_message + note  # the note says what a voice message asks for

        # availability change found by update_profile: it waits for a yes like everything else
        question = ""
        if self.new_availability is not None:
            windows = [w.model_dump() for w in self.new_availability]
            self.student_tools.pending[("availability",)] = windows
            new, affected = self.student_tools.reschedule(windows, self.student_tools._user().get("schedule", []))
            question = (f"Availability: **{self._hours(self.profile.availability)} → "
                        f"{self._hours(self.new_availability)}**.")
            for old in affected:
                moved = next((v for v in new if v["company"] == old["company"]), None)
                target = f"{moved['start']}–{moved['end']}" if moved else "no free time, so it would be removed"
                question += f"\n\n{old['company']}: {old['start']}–{old['end']} → {target}"
            question += f"\n\nShould I save {'these changes' if affected else 'this change'}? (yes/no)"
            self.new_availability = None

        system = (f"{prompts.SYSTEM_PROMPT}\nToday is {date.today():%A, %Y-%m-%d}.\nStudent profile: {self.profile.model_dump_json()}\n"
                  f"Student CV: {self.cv.model_dump_json() if self.cv else 'not uploaded'}")
        
        cv_asked = self.new_cv is not None and self._cv_key() in self.student_tools.asked
        if cv_asked:
            system += prompts.CV_ASKED_PROMPT
        elif self.show_cv:
            system += prompts.CV_UPLOADED_PROMPT
        if ("availability",) in self.student_tools.asked:
            system += prompts.AVAILABILITY_ASKED_PROMPT.format(self.student_tools.asked[("availability",)])
        if question:
            system += prompts.AVAILABILITY_NOT_SAVED_PROMPT
        if ("schedule",) in self.student_tools.asked:
            system += prompts.SCHEDULE_ASKED_PROMPT.format(self.student_tools.asked[("schedule",)])

        if ("steps",) in self.student_tools.asked:
            system += prompts.STEPS_ASKED_PROMPT.format(self.student_tools.asked[("steps",)])

        waiting_questions = {k[1]: v for k, v in self.student_tools.asked.items() if k[0] == "questions"}
        if waiting_questions:
            system += prompts.QUESTIONS_ASKED_PROMPT.format(waiting_questions)

        proposal = self.student_tools.adjust_schedule()
        if "needs_confirmation" in proposal:
            system += prompts.RESCHEDULE_PROMPT.format(proposal["new"], proposal["removed"])

        chat = llm.start_chat(system=system, tools=self.tools, messages=self.messages)

        def honest(reply_text):  # the app asks about availability, so the model's sentences about it are dropped
            reply_text = re.split(r"\**(?:Here is what I can save|Also waiting for your yes|This is what I read from your CV|Availability: \*\*)",
                                  reply_text, flags=re.I)[0].strip()
            if not question:
                return reply_text
            return re.sub(r"[^.!?\n]*\bavailability\b[^.!?\n]*[.!?](?:\s*\(yes/no\))?",
                        "", reply_text, flags=re.I).strip()

        response = llm.send(chat, llm.files_and_text(user_message, files))
        # only catches claims about the schedule, feedback or CV: "I've created five questions" is a normal answer
        claim = (r"\bI(?: have|'ve|’ve)?(?: successfully)? (?:"
                 # "I've saved your feedback", "I've updated your schedule"
                 r"(?:saved|updated|replaced|deleted|removed|cleared|created|built) (?:(?:your|the|this|that|a|new|visit) )*(?:[\w&-]+ )?(?:schedule|feedback|CV)\b"
                 # "I've added DataCorp to your schedule", "I've saved this as feedback"
                 r"|(?:saved|added|removed|moved|deleted)\b[^.?!\n]* (?:to|from|in|as) (?:your |the )?(?:schedule|feedback)\b)"
                 # "Your feedback has been saved"
                 r"|\b(?:feedback|schedule|CV)(?: for [\w ]+?)? has been(?: successfully)? (?:saved|updated|replaced|deleted|cleared|created)\b"
                 # "DataCorp has been added to your schedule"
                 r"|\bhas been(?: successfully)? (?:added to|removed from|moved in) your schedule\b"
                 # "Your availability has been updated"
                 r"|\bavailability\b[^.?!\n]*? (?:has been|is now)(?: successfully)? (?:saved|updated)\b"
                
                 r"|\bnext steps?\b[^.?!\n]* (?:has|have) been (?:added|saved|updated|deleted|marked)\b"
                 
                r"|\b(?:questions?|answers?)\b[^.?!\n]* (?:has|have) been (?:added|saved|updated|deleted|marked)\b")
        # "I've deleted all your data", "Your profile has been deleted"
        gone = r"(?:deleted|removed|erased|cleared|wiped)"
        data = r"(?:data|profile|information|everything)"
        deletion = (rf"\bI(?: have|'ve|’ve)?(?: now)?(?: successfully)? {gone} (?:(?:all|of|your|saved|personal) )*{data}\b"
                    rf"|\b{data} (?:(?:has|have) been|(?:is|are) now|was|were)(?: now)?(?: successfully)? {gone}\b(?! (?:automatically|after|when|if|once|within|from|every|at))")

        def false_deletion(words):  # if nothing is saved any more, saying it was deleted is true
            return bool(re.search(deletion, words, re.I) and not self.student_tools.done and self._delete_details())

        def false_claim(words):
            return bool(re.search(claim, words, re.I) and not self.student_tools.done) or false_deletion(words)

        text = honest(response.text or "")  # gemini sometimes answers with no text at all
        if false_claim(text):
            response = llm.send(chat, prompts.FALSE_CLAIM_PROMPT)

            text = honest(response.text or "")
        if false_deletion(text):
            text = "Nothing has been deleted yet."
            if ("delete_data",) not in self.student_tools.pending:  # otherwise the app asks for the yes below
                text += ' If you want to delete your data, write "delete everything".'
        elif false_claim(text):
            text = "Nothing has been saved yet. Could you tell me again what you want to change?"
        self.outcome = "round_cap" if getattr(response, "function_calls", None) else "answer"  # still asking for tools = it hit the limit
        if not text and not question and not self.student_tools.pending:
            if self.outcome == "answer":
                self.outcome = "no_answer"
            text = ("Your change was saved, but I couldn't write an answer." if self.student_tools.done
                    else "Sorry, I couldn't write an answer. Please try again.")
        if question:
            text = f"{text}\n\n{question}".strip()

        # the student said no to the CV: the model called reject, so forget it
        if cv_asked and self.new_cv and not self.show_cv and self._cv_key() not in self.student_tools.asked:
            self.discard_cv()

        self.student_tools.keep_unanswered()  # what was not answered keeps waiting
        self.student_tools.renumber()
        summary = self.student_tools.feedback_summary()
        if summary:
            text = re.sub(r'Save this feedback\?( \(yes/no\))?|Here is what I can save:.*?(make it shorter"\.|\Z)',
                          "", text, flags=re.S).strip()
            text = f"{text}\n\n{summary}".strip()

        waiting = []
        for key, value in self.student_tools.pending.items():
            if key[0] == "schedule":
                visits = ", ".join(f"{v['company']} {v['start']}–{v['end']}" for v in value)
                waiting.append(f"Schedule: {visits or 'no visits'}")
            elif key[0] == "availability" and not question:  # the question already shows it
                hours = ", ".join(f"{w['start']}–{w['end']}" for w in value)
                waiting.append(f"Availability: {hours or 'none'}")
            elif key[0] == "delete_data":
                lines = self._delete_details() or ["nothing is saved yet"]
                waiting.append("Delete all of this (past chats and uploaded files stay):\n  - " + "\n  - ".join(lines)
                                + '\n\nTo confirm, write exactly: "yes, delete all my data"')
            elif key[0] == "delete_feedback":
                waiting.append(f"Delete the feedback for {key[1]}")
            elif key[0] == "cv" and self.new_cv and not self.show_cv and key == self._cv_key():
                waiting.append("Save the CV details shown before")
            elif key[0] == "steps":
                items = "".join(f"\n  - {s['id']}. {s['text']} ({'done' if s['done'] else 'to do'})" for s in value)
                waiting.append(f"Next steps:{items or ' empty list'}")
            elif key[0] == "questions":
                items = "".join(f"\n  - {q['id']}. {q['question']}"
                                + (f" Answer: {q['answer']}" if q["answer"] else "")
                                + (" (asked)" if q["asked"] else "") for q in value)
                waiting.append(f"Questions for {key[1]}:{items or ' none'}")
        if waiting:
            text += "\n\nAlso waiting for your yes:\n- " + "\n- ".join(waiting)

        if self.show_cv:
            text += self._cv_question()
        messages = self.messages + [{"role": "user", "text": user_message + note}, {"role": "model", "text": text}]
        store.save_conversation(self.user_id, self.conversation_id, messages)
        self.messages = messages  # only after saving: if the database fails, the student never sees this answer
        return text
