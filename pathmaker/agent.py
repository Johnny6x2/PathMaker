from getpass import getpass

from pathmaker import llm, prompts, schemas, store, tools, users


class Agent:
    # user_id is None for guests, and their chats are not saved
    def __init__(self, user_id, conversation_id):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.messages = store.load_conversation(user_id, conversation_id) if user_id else []
        self.chat = llm.start_chat(system=prompts.SYSTEM_PROMPT, tools=[tools.match_companies, tools.get_company_info], messages=self.messages)
        self.profile = schemas.StudentProfile()

    def reply(self, user_message):
        response = self.chat.send_message(user_message)
        self.messages.append({"role": "user", "text": user_message})
        self.messages.append({"role": "model", "text": response.text})
        if self.user_id:
            store.save_conversation(self.user_id, self.conversation_id, self.messages)
        return response.text

    def move_to_user(self, user_id):
        # guest logged in: save the chat they already had
        if self.messages:
            store.save_conversation(user_id, self.conversation_id, self.messages)
        self.user_id = user_id

    def update_profile(self, user_message):
        message_with_context = (
            f"Current profile: {self.profile.model_dump_json()}\n"
            f"Student message: {user_message}")
        self.profile = llm.ask(message_with_context, system=prompts.PROFILE_EXTRACTION_PROMPT, schema=schemas.StudentProfile)


if __name__ == "__main__":
    user_id = users.log_in(input("Username: "), getpass("Password: "))
    if user_id is None:
        raise SystemExit("Wrong username or password. Create an account in the app first.")
    saved = store.list_conversations(user_id)
    print("Saved conversations:")
    for number, (_, title) in enumerate(saved, start=1):
        print(f"  {number}. {title}")
    choice = input("Type a number to open one, or a new name to start a new one: ")
    if choice.isdigit() and 1 <= int(choice) <= len(saved):
        conversation_id = saved[int(choice) - 1][0]
    else:
        conversation_id = choice
    agent = Agent(user_id, conversation_id)
    for message in agent.messages:
        print(f"{message['role']}: {message['text']}")
    while True:
        user_message = input("You: ")
        if not user_message.strip():
            continue
        if user_message.lower() in ("quit", "exit"):
            break
        agent.update_profile(user_message)
        print("PathMaker:", agent.reply(user_message))



#First run:   load -> [] -> chat starts empty -> you talk -> each reply is saved
#Second run:  load -> old messages -> chat starts WITH them -> you keep talking