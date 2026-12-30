from pathmaker import llm, prompts, schemas, store, tools
import re

class Agent:
    def __init__(self, user_id, conversation_id):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.messages = store.load_conversation(user_id, conversation_id)
        user = store.load_user(user_id) or {}
        self.profile = schemas.StudentProfile(**user.get("profile", {}))
        self.cv = schemas.StudentCV(**user["cv"]) if "cv" in user else None
        self.new_cv = None
        self.student_tools = tools.StudentTools(user_id)
        self.tools = [tools.match_companies, tools.get_company_info, tools.list_companies, tools.search_web, self.search_files, self.replace_cv, self.confirm_availability, *self.student_tools.all()]   
        self.new_availability = None   # waiting for a yes
             
    
    ### 1. Student Profile

    def update_profile(self, user_message):
        old = self.profile.availability
        message = f"Current profile: {self.profile.model_dump_json()}\nStudent message: {user_message}"
        new = llm.ask(message, system=prompts.PROFILE_EXTRACTION_PROMPT, schema=schemas.StudentProfile) or self.profile
        self.new_availability = None
        if new.availability != old:
            self.new_availability = new.availability
            new.availability = old  # keep the old one until the yes
        self.profile = new
        store.save_user(self.user_id, {"profile": self.profile.model_dump()})

    def confirm_availability(self) -> dict:
        """Save the availability change you asked about in your previous reply. Call only after the student said yes."""
        windows = self.student_tools.asked.pop(("availability",), None)
        if windows is None:
            return {"note": "There is no availability change waiting."}
        self.profile.availability = [schemas.TimeWindow(**w) for w in windows]
        store.save_user(self.user_id, {"profile": self.profile.model_dump()})
        self.student_tools.done.append(True)
        return {"saved_availability": windows, "schedule": self.student_tools.adjust_schedule()}

    def _hours(self, windows):
        return ", ".join(f"{w.start}–{w.end}" for w in windows) or "none"



    ### 2. Files

    def check_cv(self, file):  # a different CV only replaces the old one after a yes
        check = llm.ask("Is this file a CV? If it is, extract it.", system=prompts.CV_EXTRACTION_PROMPT, schema=schemas.FileCheck, file=file)
        if not (check and check.is_cv and check.cv):
            return
        if self.cv is None:
            self._store_cv(check.cv)
        elif check.cv != self.cv:
            self.new_cv = check.cv
            self.student_tools.pending[self._cv_key()] = True

    def _cv_key(self):
        return ("cv", self.new_cv.model_dump_json())

    def _store_cv(self, cv):
        store.save_user(self.user_id, {"cv": cv.model_dump()})
        self.cv = cv

    def replace_cv(self, confirmed: bool = False) -> dict:
        """Replace the saved CV with the newly uploaded one.
        Set confirmed to True only after the student said yes."""
        if self.new_cv is None:
            return {"note": "There is no new CV waiting."}
        if not self.student_tools._approved(self._cv_key(), True, confirmed):
            return {"needs_confirmation": "Replace your saved CV with the new one?"}
        self._store_cv(self.new_cv)
        self.student_tools.asked.pop(self._cv_key(), None)
        self.new_cv = None
        self.student_tools.done.append(True)
        return {"saved": "new CV"}
    
    def save_file(self, file):  # saves the file and returns a summary of it
        store.save_file(self.user_id, self.conversation_id, file)
        return llm.ask("Summarize this file in 3 sentences.", file=file)

    def search_files(self, question: str) -> dict:
        """Read the student's uploaded files again to answer a question the summaries don't cover."""
        saved = store.load_files(self.user_id, self.conversation_id)
        return {"answers": [llm.ask(question, file=(f["data"], f["mime_type"])) for f in saved]}



    ### 3. Conversation
  
    def reply(self, user_message, files=()):
        self.student_tools.new_message()
        note = ""
        for file in files:
            self.check_cv(file)
            note += f" [attached file: {self.save_file(file)}]"

        # availability change found by update_profile: it waits for a yes like everything else
        question = ""
        if self.new_availability is not None:
            self.student_tools.pending[("availability",)] = [w.model_dump() for w in self.new_availability]
            question = (f"Availability: **{self._hours(self.profile.availability)} → "
                        f"{self._hours(self.new_availability)}**. Should I save this change? (yes/no)")
            self.new_availability = None



        system = (f"{prompts.SYSTEM_PROMPT}\nStudent profile: {self.profile.model_dump_json()}\n"
                  f"Student CV: {self.cv.model_dump_json() if self.cv else 'not uploaded'}")
        if self.new_cv and self._cv_key() in self.student_tools.asked:
            system += "\nThe student was asked whether to replace their CV. If they clearly say yes, call replace_cv(confirmed=True)."

        if ("availability",) in self.student_tools.asked:
            system += (f"\nYou asked whether to change their availability to {self.student_tools.asked[('availability',)]}. "
                       "If they say yes, call confirm_availability.")
        if question:
            system += ("\nThe new availability is NOT saved yet. Never say it was saved or updated. "
                        "The app asks the yes/no question itself, so don't ask it, and don't ask for other missing information. "
                        "Handle everything else in the message now; scheduling that needs the new times waits for the yes.")
        if ("schedule",) in self.student_tools.asked:
            system += (f"\nYou proposed this schedule: {self.student_tools.asked[('schedule',)]}. "
                       "If they say yes, call confirm_schedule before any other schedule change.")

        proposal = self.student_tools.adjust_schedule()
        if "needs_confirmation" in proposal:
            system += (f"\nSome saved visits are outside the student's availability. Nothing has changed yet."
                       f"\nProposed schedule: {proposal['new']}. Visits that don't fit: {proposal['removed']}."
                       "\nIf the latest message is a clear yes to this change, call confirm_schedule. "
                       "If they already said no, don't ask again. "
                       "Otherwise, show the new times and ask if they want to reschedule.")

        chat = llm.start_chat(system=system, tools=self.tools, messages=self.messages)

        def honest(reply_text):  # while the question is open, drop sentences saying it's already saved
            if not question:
                return reply_text
            return re.sub(r"[^.!?\n]*\bavailability\b[^.!?\n]*\b(?:saved|updated)\b[^.!?\n]*[.!?]",
                        "", reply_text, flags=re.I).strip()

        response = llm.send(chat, llm.files_and_text(user_message, files))
        text = honest(response.text)

        claim = (r"\b(?:I(?: have|'ve|’ve)?(?: successfully)? (?:saved|updated|replaced|deleted|removed|added|moved|built|created)"
                 r"|(?:feedback|schedule)(?: for [\w ]+?)? has been(?: successfully)? (?:saved|updated|deleted|created)"
                 r"|availability\b[^.!?\n]*? has been(?: successfully)? (?:saved|updated)"  # new
                 r"|has been(?: successfully)? (?:added to|removed from|moved in) your schedule)\b")
        if re.search(claim, text, re.I) and not self.student_tools.done:
            response = llm.send(chat, "SYSTEM CHECK: nothing was saved or deleted. Call the right tool now, "
                                    "or ask the student to confirm. Do not claim it is done.")
            text = honest(response.text)
        if re.search(claim, text, re.I) and not self.student_tools.done:
            text = "Nothing has been saved yet. Could you tell me again what you want to change?"

        if question:
            text = f"{text}\n\n{question}".strip()

        self.student_tools.keep_unanswered()
        summary = self.student_tools.feedback_summary()
        if summary:
            text = re.sub(r'Save this feedback\?( \(yes/no\))?|Here is what I can save:.*?(make it shorter"\.|\Z)',
                          "", text, flags=re.S).strip()
            text = f"{text}\n\n{summary}".strip()
        if self.new_cv and self._cv_key() in self.student_tools.pending:
            text += "\n\nYou already have a CV saved. Replace it with the new one? (yes/no)"
        
        waiting = []
        for key, value in self.student_tools.pending.items():
            if key[0] == "schedule":
                visits = ", ".join(f"{v['company']} {v['start']}–{v['end']}" for v in value)
                waiting.append(f"Schedule: {visits or 'no visits'}")
            elif key[0] == "availability" and not question:  # question already shows it
                hours = ", ".join(f"{w['start']}–{w['end']}" for w in value)
                waiting.append(f"Availability: {hours or 'none'}")
            elif key[0] == "delete_feedback":
                waiting.append(f"Delete the feedback for {key[1]}")

        if waiting:
            text += "\n\nAlso waiting for your yes:\n- " + "\n- ".join(waiting)
        
        return self._finish(user_message + note, text)

    def _finish(self, user_text, text):  # saves the two messages and returns the reply
        self.messages.append({"role": "user", "text": user_text})
        self.messages.append({"role": "model", "text": text})
        store.save_conversation(self.user_id, self.conversation_id, self.messages)
        return text
