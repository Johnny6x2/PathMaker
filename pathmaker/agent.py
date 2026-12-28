from pathmaker import llm, prompts, schemas, store, tools


class Agent:
    def __init__(self, user_id, conversation_id):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.messages = store.load_conversation(user_id, conversation_id)
        user = store.load_user(user_id) or {}
        self.profile = schemas.StudentProfile(**user.get("profile", {}))
        self.cv = schemas.StudentCV(**user["cv"]) if "cv" in user else None
        self.tools = [tools.match_companies, tools.get_company_info, tools.search_web, self.search_files]
    
    ### 1. Student Profile

    def update_profile(self, user_message):
        message = f"Current profile: {self.profile.model_dump_json()}\nStudent message: {user_message}"
        self.profile = llm.ask(message, system=prompts.PROFILE_EXTRACTION_PROMPT, schema=schemas.StudentProfile) or self.profile
        store.save_user(self.user_id, {"profile": self.profile.model_dump()})



    ### 2. Files

    def check_cv(self, file):  # if the file is a CV, it replaces the old one
        check = llm.ask("Is this file a CV? If it is, extract it.", system=prompts.CV_EXTRACTION_PROMPT, schema=schemas.FileCheck, file=file)
        if check and check.is_cv and check.cv:
            self.cv = check.cv
            store.save_user(self.user_id, {"cv": self.cv.model_dump()})
    
    def save_file(self, file):  # saves the file and returns a summary of it
        store.save_file(self.user_id, self.conversation_id, file)
        return llm.ask("Summarize this file in 3 sentences.", file=file)

    def search_files(self, question: str) -> dict:
        """Read the student's uploaded files again to answer a question the summaries don't cover."""
        saved = store.load_files(self.user_id, self.conversation_id)
        return {"answers": [llm.ask(question, file=(f["data"], f["mime_type"])) for f in saved]}



    ### 3. Conversation
  
    def reply(self, user_message, files=()):
        note = ""
        for file in files:
            self.check_cv(file)
            note += f" [attached file: {self.save_file(file)}]"
        system = (f"{prompts.SYSTEM_PROMPT}\nStudent profile: {self.profile.model_dump_json()}\n"
                  f"Student CV: {self.cv.model_dump_json() if self.cv else 'not uploaded'}")
        chat = llm.start_chat(system=system, tools=self.tools, messages=self.messages)
        response = chat.send_message(llm.files_and_text(user_message, files))
        self.messages.append({"role": "user", "text": user_message + note})
        self.messages.append({"role": "model", "text": response.text})
        store.save_conversation(self.user_id, self.conversation_id, self.messages)
        return response.text
