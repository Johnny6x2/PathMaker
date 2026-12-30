from pathmaker import documents, llm, prompts, schemas, store, tools
import re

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
        self.tools = [tools.match_companies, tools.get_company_info, tools.list_companies, tools.search_web, 
                      self.search_files, self.save_cv, self.correct_cv, *self.student_tools.all()]           
    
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
        if not (confirmed and self._cv_key() in self.student_tools.asked):
            self.show_cv = True
            return {"needs_confirmation": "Not saved yet. The details and the yes or no question are added after your answer. "
                                          "Don't list the details and don't ask if they are right."}
        self.confirm_cv()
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
        self.show_cv = False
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
            system += ("\nThe student was shown the details read from their CV and asked if they are right. If they clearly say yes, "
                       "call save_cv(confirmed=True). If they want to change something, call correct_cv. If they say no, don't save it.")
        elif self.show_cv:
            system += ("\nThe student just uploaded a CV. The details read from it are shown right after your answer, with the question if they are right. "
                       "Don't list them, don't ask if they are right, don't ask for the CV and don't say it was saved.")
        chat = llm.start_chat(system=system, tools=self.tools, messages=self.messages)

        def honest(reply_text):  # while the question is open, drop sentences saying it's already saved
            if not question:
                return reply_text
            return re.sub(r"[^.!?\n]*\bavailability\b[^.!?\n]*\b(?:saved|updated)\b[^.!?\n]*[.!?]",
                        "", reply_text, flags=re.I).strip()

        response = llm.send(chat, llm.files_and_text(user_message, files))
        text = honest(response.text)

        # only catches claims about the schedule, feedback or CV: "I've created five questions" is a normal answer
        claim = (r"\bI(?: have|'ve|’ve)?(?: successfully)? (?:"
                 # "I've saved your feedback", "I've updated your schedule"
                 r"(?:saved|updated|replaced|deleted|removed|created|built) (?:(?:your|the|this|that|a|new|visit) )*(?:[\w&-]+ )?(?:schedule|feedback|CV)\b"
                 # "I've added DataCorp to your schedule", "I've saved this as feedback"
                 r"|(?:saved|added|removed|moved|deleted)\b[^.?!\n]* (?:to|from|in|as) (?:your |the )?(?:schedule|feedback)\b)"
                 # "Your feedback has been saved"
                 r"|\b(?:feedback|schedule|CV)(?: for [\w ]+?)? has been(?: successfully)? (?:saved|updated|replaced|deleted|created)\b"
                 # "DataCorp has been added to your schedule"
                 r"|\bhas been(?: successfully)? (?:added to|removed from|moved in) your schedule\b")
        if re.search(claim, response.text or "", re.I) and not self.student_tools.done:
            response = llm.send(chat, "SYSTEM CHECK: nothing was saved or deleted. Call the right tool now, "
                                      "or ask the student to confirm. Do not claim it is done.")
        text = response.text
        if not text:  # gemini sometimes answers with no text at all
            text = ("Your change was saved, but I couldn't write an answer." if self.student_tools.done
                    else "Sorry, I couldn't write an answer. Please try again.")
        if re.search(claim, text, re.I) and not self.student_tools.done:
            text = "Nothing has been saved yet. Could you tell me again what you want to change?"

        if self.show_cv:
            text += self._cv_question()
        self.messages.append({"role": "user", "text": user_message + note})
        self.messages.append({"role": "model", "text": text})
        store.save_conversation(self.user_id, self.conversation_id, self.messages)
        return text
