import logging
import uuid
import streamlit as st

from pathmaker.agent import Agent

DISCLOSURE = ("You are chatting with an AI assistant, not a person. "
              "Its answers can be wrong, so check important details with the companies.")

log = logging.getLogger(__name__)

st.set_page_config(page_title = "PathMaker", page_icon = "🧭", layout = "centered")
st.title("PathMaker")
st.info(DISCLOSURE)


def new_chat():
    """A fresh conversation: its own id and its own agent."""
    return {"shown": [], "agent": Agent(uuid.uuid4().hex)}


#Everything that must last between runs lives in one dict, made once per browser tab.
if "chat" not in st.session_state:
    st.session_state.chat = new_chat()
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
    if st.button("Clear conversation"):
        st.session_state.chat = new_chat()
        st.rerun()