import logging
import uuid
import streamlit as st
from pymongo.errors import PyMongoError
from pathmaker import config, store, tracing
from pathmaker.agent import Agent

DISCLOSURE = ("You are chatting with an AI assistant, not a person. "
              "Its answers can be wrong, so check important details with the companies.")

NOTICE = ("This is a demo: please use fictional data and do not enter real personal information. "
          "Attached files are sent to Google Gemini and stored.")

TAGLINE = "Your AI guide to the career fair"

WELCOME = ("Hi! I'm PathMaker. I can match you with companies, plan your visits around your free time "
           "and prepare questions for each stand.\n\n"
           "You could start with:\n"
           "- *I study Data Science and I like machine learning.*\n"
           "- *I'm free from 10h to 13h, build me a schedule.*\n"
           "- *Which companies fit me?*\n"
           "- *Give me questions for DataCorp.*\n\n"
           "You can also attach your CV (PDF or image) or record a voice message.")

ASSISTANT_AVATAR = "🧭"  #the same compass as the page icon

log = logging.getLogger(__name__)

tracing.setup()

st.set_page_config(page_title = "PathMaker", page_icon = "🧭", layout = "centered")
st.title("PathMaker")
st.caption(TAGLINE)
st.info(DISCLOSURE)
st.caption(NOTICE)


def open_chat(user_id = None, conversation_id = None):
    #no conversation_id = new chat, so we make a random id for it
    agent = Agent(user_id, conversation_id or uuid.uuid4().hex)
    #gemini calls itself "model" but streamlit wants "assistant"
    shown = [("user" if m["role"] == "user" else "assistant", m["text"]) for m in agent.messages]
    return {"shown": shown, "agent": agent}


def show_login():
    st.markdown("PathMaker helps you make the most of the career fair:\n"
                "- Suggests the companies that fit you\n"
                "- Plans your visits around your free time\n"
                "- Prepares questions for each stand")
    st.caption("Sign in with your Google account to start. PathMaker does not store your Google name or email.")
    #people must know about the automatic deletion before they sign in
    st.caption(f"Accounts are deleted, with their chats and files, after {config.INACTIVE_DAYS} days without activity.")
    st.button("Sign in with Google", on_click = st.login, type = "primary", icon = ":material/login:")


def log_out():
    st.session_state.clear()  #forgets the chat
    st.logout()  #ends the Google sign-in


@st.dialog("⚠️ Delete your account?")
def confirm_delete_account(user):
    st.warning("This deletes your profile, CV, files and chats. It cannot be undone.")
    if st.button("Yes, delete everything", type = "primary"):
        try:
            store.delete_account(user["id"])
        except (PyMongoError, RuntimeError):
            log.exception("The account could not be deleted")
            st.error("Something went wrong. Please try again in a moment.")
            return
        log_out()
    if st.button("Cancel"):
        st.rerun()  #closes the pop-up


def show_account(user, chat):
    st.write(f"Logged in as **{user['name']}**")
    st.button("Log out", on_click = log_out)
    st.subheader("Your conversations")
    for conversation_id, title in store.list_conversations(user["id"]):
        #the one already open is greyed out
        is_open = conversation_id == chat["agent"].conversation_id
        open_column, delete_column = st.columns([5, 1], gap = "xsmall", vertical_alignment = "center")
        if open_column.button(title or "Untitled", key = conversation_id, disabled = is_open, width = "stretch", wrap = False):
            st.session_state.chat = open_chat(user["id"], conversation_id)
            st.rerun()
        with delete_column.popover("", icon = ":material/more_vert:", type = "tertiary", key = f"menu_{conversation_id}"):
            st.write("Delete this chat and its files?")
            if st.button("Delete", key = f"delete_{conversation_id}"):
                store.delete_conversation(user["id"], conversation_id)
                if is_open:
                    st.session_state.pop("chat")  #the next run opens a new one
                st.rerun()
    st.divider()
    st.subheader("Your data")
    st.caption("You can also write \u201cdelete everything\u201d in the chat to erase your saved details: "
               "profile, CV, schedule, feedback, next steps and questions. Chats and files are removed with the delete buttons.")
    if st.button("Delete account", icon = ":material/delete:"):
        confirm_delete_account(user)


#nobody signed in = show only the sign-in button and stop here
if not st.user.is_logged_in:
    show_login()
    st.stop()
#sub is the anonymous id Google gives this user, and it is what we save the chats under
user = {"id": st.user.sub, "name": getattr(st.user, "name", None) or "student"}
user_id = user["id"]

#streamlit reruns this whole file on every click, so the chat has to live in session_state
if "chat" not in st.session_state:
    #opening the app counts as activity, because streamlit keeps people signed in and they may not log in again for weeks
    #it is inside this if so it runs when the app is opened and not on every click
    try:
        store.mark_active(user_id)
        st.session_state.chat = open_chat(user_id)
    except (PyMongoError, RuntimeError):
        log.exception("The database failed")
        st.error("PathMaker is not available right now. Please try again in a moment.")
        st.stop()
chat = st.session_state.chat

#draw the old messages again
for role, text in chat["shown"]:
    with st.chat_message(role, avatar = ASSISTANT_AVATAR if role == "assistant" else None):
        st.markdown(text)

#a new chat is a blank page, so the assistant says hello first. It disappears when the student sends a message.
welcome = st.empty()
if not chat["shown"]:
    with welcome.container():
        with st.chat_message("assistant", avatar = ASSISTANT_AVATAR):
            st.markdown(WELCOME)

if message := st.chat_input("Tell me what you are looking for at the fair", max_chars=config.MAX_CHARS,submit_mode="disable",
                            accept_file="multiple", accept_audio=True, max_upload_size=10, file_type=["pdf", "png", "jpg", "jpeg", "mp3", "wav"]):
    if len(message.files) > config.MAX_FILES:
        st.warning(f"Only the first {config.MAX_FILES} files were read.")
    attached = list(message.files)[:config.MAX_FILES]
    files = [(a.getvalue(), a.type.replace("x-wav", "wav")) for a in attached]
    voice = (message.audio.getvalue(), message.audio.type.replace("x-wav", "wav")) if message.audio else None
    message = message.text or ("Look at these files." if files else "")
    welcome.empty()
    with st.chat_message("user"):
        names = "".join(f"\n\n📎 {a.name}" for a in attached)
        shown = (message or "🎤 Voice message") + names
        bubble = st.empty()
        bubble.markdown(shown)
    with st.chat_message("assistant", avatar = ASSISTANT_AVATAR):
        with st.spinner("Thinking..."):
            try:
                with tracing.agent_turn(message, chat["agent"].conversation_id) as turn:
                    if voice:  #the recording becomes text, and the student sees what was understood
                        message = f"{message} {chat['agent'].transcribe(voice)}".strip()
                        shown = (message or "🎤 Voice message") + names
                        bubble.markdown(shown)
                    if message:
                        try:
                            chat["agent"].update_profile(message)
                        except Exception as error:
                            #The profile only helps the next answers, so if it fails this answer must still arrive
                            log.warning("The profile could not be updated this time: %s", type(error).__name__)
                        reply = chat["agent"].reply(message, files)
                        outcome = chat["agent"].outcome
                    else:
                        reply = "I couldn't hear anything in that recording. Please try again or type your message."
                        outcome = "answer"
                    tracing.end_turn(turn, reply, outcome)
            except Exception as error:
                log.exception("The agent failed")
                if getattr(error, "code", None) == 429:
                    reply = "Too many requests right now. Please wait a minute and try again."
                else:
                    reply = "Sorry, something went wrong. Please try again in a moment."
        st.markdown(reply)
    chat["shown"] += [("user", shown), ("assistant", reply)]

with st.sidebar:
    if st.button("New conversation", type = "primary", icon = ":material/add:"):
        st.session_state.chat = open_chat(user_id)
        st.rerun()
    try:
        show_account(user, chat)
    except (PyMongoError, RuntimeError):
        log.exception("The database failed")
        st.error("Your conversations are not available right now. Please try again in a moment.")
