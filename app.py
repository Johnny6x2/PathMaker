import logging
import uuid
import streamlit as st
from pymongo.errors import PyMongoError

from pathmaker import store, users
from pathmaker.agent import Agent

DISCLOSURE = ("You are chatting with an AI assistant, not a person. "
              "Its answers can be wrong, so check important details with the companies.")

log = logging.getLogger(__name__)

st.set_page_config(page_title = "PathMaker", page_icon = "🧭", layout = "centered")
st.title("PathMaker")
st.info(DISCLOSURE)


def open_chat(user_id, conversation_id = None):
    """Open a saved conversation, or a fresh one if no id is given."""
    agent = Agent(user_id, conversation_id or uuid.uuid4().hex)
    shown = [("user" if m["role"] == "user" else "assistant", m["text"]) for m in agent.messages]
    return {"shown": shown, "agent": agent}


def show_login():
    """The login and sign-up forms. Reruns the page once the user is in."""
    login_tab, signup_tab = st.tabs(["Log in", "Create account"])
    user_id = None
    with login_tab, st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type = "password")
        if st.form_submit_button("Log in"):
            user_id = users.log_in(username, password)
            if user_id is None:
                st.error("Wrong username or password.")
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
                except ValueError as error:
                    st.error(str(error))
    if user_id is not None:
        st.session_state.user = {"id": user_id, "name": username.strip()}
        st.rerun()


def show_chat(user):
    #Everything that must last between runs lives in one dict, made once per login.
    if "chat" not in st.session_state:
        st.session_state.chat = open_chat(user["id"])
    chat = st.session_state.chat

    for role, text in chat["shown"]:
        with st.chat_message(role):
            st.markdown(text)

    if message := st.chat_input("Tell me what you are looking for at the fair", submit_mode = "disable"):
        with st.chat_message("user"):
            st.markdown(message)
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    reply = chat["agent"].reply(message)
                except Exception:
                    log.exception("The agent failed")
                    reply = "Sorry, something went wrong. Please try again in a moment."
            st.markdown(reply)
        chat["shown"] += [("user", message), ("assistant", reply)]

    with st.sidebar:
        st.write(f"Logged in as **{user['name']}**")
        if st.button("Log out"):
            st.session_state.clear()
            st.rerun()
        if st.button("New conversation"):
            st.session_state.chat = open_chat(user["id"])
            st.rerun()
        st.subheader("Your conversations")
        for conversation_id, title in store.list_conversations(user["id"]):
            is_open = conversation_id == chat["agent"].conversation_id
            if st.button(title or "Untitled", key = conversation_id, disabled = is_open, width = "stretch"):
                st.session_state.chat = open_chat(user["id"], conversation_id)
                st.rerun()


try:
    if "user" in st.session_state:
        show_chat(st.session_state.user)
    else:
        show_login()
except (PyMongoError, RuntimeError):
    log.exception("The database failed")
    st.error("The database is not available right now. Please try again in a moment.")
