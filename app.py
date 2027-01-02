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

log = logging.getLogger(__name__)

tracing.setup()

st.set_page_config(page_title = "PathMaker", page_icon = "🧭", layout = "centered")
st.title("PathMaker")
st.info(DISCLOSURE)
st.caption(NOTICE)


def open_chat(user_id = None, conversation_id = None):
    #no conversation_id = new chat, so we make a random id for it
    agent = Agent(user_id, conversation_id or uuid.uuid4().hex)
    #gemini calls itself "model" but streamlit wants "assistant"
    shown = [("user" if m["role"] == "user" else "assistant", m["text"]) for m in agent.messages]
    return {"shown": shown, "agent": agent}


def show_login():
    st.caption("Sign in with your Google account to start. PathMaker does not store your Google name or email.")
    #people must know about the automatic deletion before they sign in
    st.caption(f"Accounts are deleted, with their chats and files, after {config.INACTIVE_DAYS} days without activity.")
    st.button("Sign in with Google", on_click = st.login)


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
    if st.button("Delete account"):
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
    with st.chat_message(role):
        st.markdown(text)

if message := st.chat_input("Tell me what you are looking for at the fair", submit_mode="disable",
                            accept_file="multiple", accept_audio=True, max_upload_size=10, file_type=["pdf", "png", "jpg", "jpeg", "mp3", "wav"]):
    attached = list(message.files) + ([message.audio] if message.audio else [])
    files = [(a.getvalue(), a.type.replace("x-wav", "wav")) for a in attached]
    message = message.text or "Look at these files."
    with st.chat_message("user"):
        shown = message + "".join(f"\n\n📎 {a.name}" for a in attached)
        st.markdown(shown)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                with tracing.agent_turn(message, chat["agent"].conversation_id) as turn:
                    try:
                        chat["agent"].update_profile(message)
                    except Exception as error:
                        #The profile only helps the next answers, so if it fails this answer must still arrive
                        log.warning("The profile could not be updated this time: %s", type(error).__name__)
                    reply = chat["agent"].reply(message, files)
                    tracing.end_turn(turn, reply)
            except Exception:
                log.exception("The agent failed")
                reply = "Sorry, something went wrong. Please try again in a moment."
        st.markdown(reply)
    chat["shown"] += [("user", shown), ("assistant", reply)]

with st.sidebar:
    if st.button("New conversation"):
        st.session_state.chat = open_chat(user_id)
        st.rerun()
    try:
        show_account(user, chat)
    except (PyMongoError, RuntimeError):
        log.exception("The database failed")
        st.error("Your conversations are not available right now. Please try again in a moment.")
