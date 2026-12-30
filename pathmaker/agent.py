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
        self.tools = [tools.match_companies, tools.get_company_info, tools.list_companies, tools.search_web, 
                      self.search_files,self.replace_cv, *self.student_tools.all()]           
    
    ### 1. Student Profile

    def update_profile(self, user_message):
        message = f"Current profile: {self.profile.model_dump_json()}\nStudent message: {user_message}"
        self.profile = llm.ask(message, system=prompts.PROFILE_EXTRACTION_PROMPT, schema=schemas.StudentProfile) or self.profile
        store.save_user(self.user_id, {"profile": self.profile.model_dump()})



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
        system = (f"{prompts.SYSTEM_PROMPT}\nStudent profile: {self.profile.model_dump_json()}\n"
                  f"Student CV: {self.cv.model_dump_json() if self.cv else 'not uploaded'}")
        if self.new_cv and self._cv_key() in self.student_tools.asked:
            system += "\nThe student was asked whether to replace their CV. If they clearly say yes, call replace_cv(confirmed=True)."
        chat = llm.start_chat(system=system, tools=self.tools, messages=self.messages)
        response = llm.send(chat, llm.files_and_text(user_message, files))

        claim = (r"\b(?:I(?: have|'ve|’ve)?(?: successfully)? (?:saved|updated|replaced|deleted|removed|added|moved|built|created)"
            r"|(?:feedback|schedule)(?: for [\w ]+?)? has been(?: successfully)? (?:saved|updated|deleted|created)"
            r"|has been(?: successfully)? (?:added to|removed from|moved in) your schedule)\b")
        if re.search(claim, response.text, re.I) and not self.student_tools.done:
            response = llm.send(chat, "SYSTEM CHECK: nothing was saved or deleted. Call the right tool now, "
                                      "or ask the student to confirm. Do not claim it is done.")
        text = response.text
        if re.search(claim, text, re.I) and not self.student_tools.done:
            text = "Nothing has been saved yet. Could you tell me again what you want to change?"

        if self.new_cv and self._cv_key() in self.student_tools.pending:
            text += "\n\nYou already have a CV saved. Replace it with the new one? (yes/no)"
        self.messages.append({"role": "user", "text": user_message + note})
        self.messages.append({"role": "model", "text": text})
        store.save_conversation(self.user_id, self.conversation_id, self.messages)
        return text
