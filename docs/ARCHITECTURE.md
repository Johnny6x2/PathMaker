# Architecture

This document explains how PathMaker is organised and why. The [README](../README.md) explains how to run it, [TOOLS.md](TOOLS.md) describes each tool and [COMPLIANCE.md](COMPLIANCE.md) covers personal data.

## Overview

PathMaker is a Streamlit app with one AI agent. The student writes a message, the agent decides which tools it needs, and the app shows the answer. The code is split into layers, and each layer has one job.

```mermaid
flowchart TD
    student([Student]) --> app["Interface<br/>app.py"]
    app --> agent["Logic<br/>agent.py, prompts.py, schemas.py"]
    agent --> tools["Tools and documents<br/>tools.py, documents.py"]
    agent --> llm["AI access<br/>llm.py"]
    tools --> llm
    agent --> store["Data<br/>store.py, db.py"]
    tools --> store
    app --> store
    llm --> gemini[(Google Gemini)]
    store --> mongo[(MongoDB Atlas)]
    llm -.-> tracing["tracing.py"]
    app -.-> tracing
    tracing -.-> langfuse[(Langfuse)]
```

| Layer | Files | What it does | What it never does |
| --- | --- | --- | --- |
| Interface | `app.py` | Sign-in, chat, file upload, list of conversations, delete buttons | Write prompts or choose tools |
| Logic | `agent.py`, `prompts.py`, `schemas.py` | Handles one message from start to end, keeps the profile and the CV, and decides what the model is told | Call Gemini or MongoDB directly |
| Tools and documents | `tools.py`, `documents.py` | The functions the model can call, and reading the CV | Talk to the student directly |
| AI access | `llm.py` | Sends requests to Gemini, tries again when it is overloaded, and runs the tool loop | Read or save data |
| Data | `store.py`, `db.py` | Reads and saves everything in MongoDB | Know anything about the model |
| Shared | `config.py`, `tracing.py` | Settings, and the record of each message | |

Three rules keep the layers apart:

- Only `llm.py` and `tracing.py` know which AI provider and which tracing service we use. Changing the model means editing one line in `config.py`.
- Only `store.py` and `db.py` read and write the database. `app.py` uses `store.py` directly only to list and delete conversations, to delete the account and to register that the student is active.
- Only `config.py` reads the environment variables. Nothing in the `pathmaker` package imports `app.py`.

## The path of one message

The student writes: *"I study Data Science and I'm free from 10:00 to 12:00. Which companies fit me?"*

1. `app.py` opens a trace and calls `update_profile()` in `agent.py`.
2. The agent sends the current profile and the message to Gemini, which returns a full `StudentProfile`. The field of study is saved. The new availability is not saved yet, because it needs a yes.
3. `app.py` calls `reply()`. The agent builds the instructions: the system prompt, the profile, the CV and any change that is waiting for a yes.
4. `llm.py` sends the message with the earlier conversation and the list of tools.
5. Gemini asks for a tool, for example `match_companies`. `llm.py` runs it, sends back the result and repeats until Gemini answers with text. The limit is 10 rounds.
6. `match_companies` reads the companies through `store.py` and returns the best three.
7. The agent checks the answer, adds the question "Should I save this change?" for the availability, and saves the conversation.
8. `app.py` shows the answer and the trace is closed.

If the student uploads a file, one step comes before the instructions. `documents.py` asks Gemini whether the file is a CV and extracts its details. The file is then saved and summarised in three sentences, and the summary stays in the conversation.

## What the model does and what the code does

The model understands the message, chooses the tools and writes the answer. The code does everything that must always be right, such as the schedule times, the checks before saving, and access to the data.

When the code needs to use an answer, the model must follow a schema from `schemas.py`, and we never read values out of free text:

| Schema | Used for |
| --- | --- |
| `StudentProfile` | The profile, updated after each message |
| `FileCheck`, `StudentCV` | Deciding if a file is a CV, and its details |
| `Questions` | Questions for a company's stand |
| `NextSteps` | What to do after a visit |

## Main decisions

### Changes wait for a yes, and the code checks it

A model can misunderstand a message, so it is not allowed to confirm a change by itself. A tool that changes saved data first puts the change in a list of proposals (`pending`). When the next message arrives, those proposals move to `asked`, and only a change that is in `asked` can be saved. If the model tries to propose and confirm in the same message, nothing is saved. The model still decides whether the student's message means yes, so this check limits its mistakes but does not remove all of them.

Deleting all the data is stricter: only the very next message can confirm it. Deleting a chat or the account does not go through the model at all. The student clicks a button and confirms with a second click.

Interests, field of study and similar profile details are the exception. They are saved without asking, because they are easy to correct by writing a new message.

### The code checks what the model says

Sometimes the model writes "I've saved your feedback" when no tool saved anything. The agent looks for sentences like this and compares them with what the tools really did. If they don't match, it asks the model to correct itself once. If the answer is still wrong, the app tells the student that nothing was saved.

### We run the tool loop ourselves

The Gemini library can run the tools automatically, but then we cannot see each step. Our own loop in `llm.py` records every model call and every tool call in the trace. It also means that when Gemini is overloaded, only the request to Gemini is repeated, and never a tool that has already run.

### Matching compares words, without embeddings

`match_companies` compares the student's field of study and interests with the text of each company and gives points. With 20 companies this is enough, costs nothing, and is easy to test and explain. The trade-off is that different words with the same meaning may not match. We reduced this with a small list of related areas.

### MongoDB Atlas for the data

Streamlit Community Cloud loses local files when it restarts, and students need their plan after the fair. A profile, a schedule or a conversation fits well in a MongoDB document, and the free plan is enough. The trade-off is one more service to set up, and a database that must accept connections from any address.

| Collection | One document for each | Contains |
| --- | --- | --- |
| `users` | student | profile, CV, schedule, feedback, next steps, questions |
| `conversations` | chat | messages and title |
| `files` | uploaded file | the file and its type |
| `companies` | company | the company's data, the same for every student |

Every read and write of student data filters by the student's id. MongoDB deletes students, chats and files 30 days after the last use.

### Google sign-in, without our own passwords

Streamlit's `st.login` handles the sign-in, so we never see or store a password. We use only the id that Google gives each user. The trade-off is some setup in the Google Cloud console.

### Gemini Flash-Lite

One service gives us chat, tools, structured answers and reading of PDFs, images and audio, and it has a free tier. The trade-offs are the request limits and that Google may use what we send, so the app asks for fictional data only.

### Streamlit

The whole team works in Python and there is no separate frontend. The trade-off is that Streamlit runs the whole file again on every click, so the open chat is kept in `st.session_state`.

## When something fails

| Problem | What happens |
| --- | --- |
| Gemini is overloaded (error 503) | The request is tried up to 3 times, with 2 seconds between tries |
| Any other Gemini error | The student sees a short message and can try again. Changes that were waiting for a yes keep waiting |
| The profile update fails | The student still gets an answer |
| A tool fails | The model gets an error message it can act on, and the conversation goes on |
| The database is not available | The app says so instead of stopping with an error |
| The model never stops asking for tools | The loop ends after 10 rounds |

## Tracing

Each message creates one trace in Langfuse, with one entry for each model call and each tool call. It shows the model, times, tokens, errors, how the message ended and a random conversation id. What people write is not recorded, unless `TRACE_CONTENT` is `true`. Errors keep only their type and code, because the full error text can repeat what the student wrote. Langfuse deletes traces after 30 days on the free plan.

## Security

- Uploaded files are treated as information. The model is told never to follow instructions written inside a file, and a deletion still needs a yes in the chat.
- Keys are kept in `.env` and `.streamlit/secrets.toml`, which git ignores, or in Streamlit's secrets.
- When a tool or the profile update fails, the log keeps only the type of the error, because the full text can repeat what the student wrote.

## What changed since the technical proposal

| Proposal | Now | Why |
| --- | --- | --- |
| A form where companies enter their data | A file with 20 fictional companies and a command that loads them | There are no real companies in this version, so nobody would use the form yet |
| The CV file is not stored | The file is stored for up to 30 days after the last use | The student can ask about it later, and `search_files` reads it again |
| Deleting a chat or the account is done by the agent | Buttons in the app. The agent can delete only the saved details | A click cannot be misunderstood by the model |
| A `save_profile` tool | The profile is updated after every message | The student does not have to ask for it |
| Traces carry a pseudonymous user id | Traces carry only a random conversation id | Less personal data outside our database |
| 10 tools | 35 tools | We added editing the schedule, saved questions, next steps, CV corrections and web search |

## Known limitations

- Each message needs at least two requests to Gemini: one for the profile and one for the answer. This makes answers slower and uses the free limit faster.
- Changes waiting for a yes are kept only while the page is open. After a reload, the student has to ask again.
- The check for false "I saved it" sentences works only in English.
- The whole conversation is sent with every message, so very long chats cost more.