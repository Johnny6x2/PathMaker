import logging
import uuid
import streamlit as st
from pymongo.errors import PyMongoError

from pathmaker import store, users
from pathmaker.agent import Agent

DISCLOSURE = ("You are chatting with an AI assistant, not a person. "
              "Its answers can be wrong, so check important details with the companies.")

NOTICE = ("This is a demo: please use fictional data and do not enter real personal information "
          "or a password you use anywhere else.")

log = logging.getLogger(__name__)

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
    st.caption("Log in or create an account to start.")
    login_tab, signup_tab = st.tabs(["Log in", "Create account"])
    user_id = None  #stays None until one of the two forms works
    with login_tab, st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type = "password")
        if st.form_submit_button("Log in"):
            user_id = users.log_in(username, password)
            if user_id is None:
                st.error("Wrong username or password.")
            else:
                name = username.strip()
    with signup_tab, st.form("signup"):
        username = st.text_input("Username")
        password = st.text_input("Password", type = "password")
        repeated = st.text_input("Repeat password", type = "password")
        if st.form_submit_button("Create account"):
            if password != repeated:
                st.error("The passwords do not match.")
            else:
                try:
                    user_id = users.create_user(username, password)
                    name = username.strip()
                except ValueError as error:  #username taken, password too short...
                    st.error(str(error))
    if user_id is not None:
        # start a new chat for the logged-in user
        st.session_state.pop("chat", None)
        st.session_state.user = {"id": user_id, "name": name}
        st.rerun()


@st.dialog("⚠️ Delete your account?")
def confirm_delete_account(user):
    st.warning("This deletes your account, profile, CV, files and chats. It cannot be undone.")
    with st.form("delete_account"):
        password = st.text_input("Type your password to confirm", type = "password")
        confirmed = st.form_submit_button("Delete my account", type = "primary")
    if st.button("Cancel"):
        st.rerun()  #closes the pop-up
    if confirmed:
        try:
            if users.log_in(user["name"], password) != user["id"]:
                st.error("Wrong password.")
                return
            store.delete_account(user["id"])
        except (PyMongoError, RuntimeError):
            log.exception("The account could not be deleted")
            st.error("Something went wrong. Please try again in a moment.")
            return
        st.session_state.clear()
        st.rerun()


def show_account(user, chat):
    st.write(f"Logged in as **{user['name']}**")
    if st.button("Log out"):
        st.session_state.clear()  #forgets the user and the chat, so back to the login
        st.rerun()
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


#nobody logged in = show only the login and stop here
user = st.session_state.get("user")
if not user:
    try:
        show_login()
    except (PyMongoError, RuntimeError):
        log.exception("The database failed")
        st.error("Accounts are not available right now. Please try again in a moment.")
    st.stop()
user_id = user["id"]

#streamlit reruns this whole file on every click, so the chat has to live in session_state
if "chat" not in st.session_state:
    st.session_state.chat = open_chat(user_id)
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
                chat["agent"].update_profile(message)
                reply = chat["agent"].reply(message, files)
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
