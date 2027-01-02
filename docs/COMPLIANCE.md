# PathMaker: personal data and compliance

Status as of 30 December 2026. This describes how the application handles personal data and what was checked.

## What the application is

PathMaker is an AI assistant for students at a career fair. A student signs in with Google, chats with the assistant and can upload a CV. The assistant suggests companies, plans visits and prepares questions. It runs on Streamlit Community Cloud and uses Google Gemini as its language model.

## AI disclosure

Every page shows a banner above the chat saying that the user is talking to an AI assistant and that its answers can be wrong, as Article 50 of the EU AI Act requires. A second line says the application is a demo, asks users to enter fictional data only and not to enter real personal information, and says that attached files are sent to Google Gemini and stored. The banner is part of the interface layer and is shown on every run.

## Personal data we handle

| Data | Where it comes from | Where it is stored |
| --- | --- | --- |
| Anonymous user id | Google sign-in (the `sub` identifier) | MongoDB Atlas, as the key of every record |
| Profile: name, age, field of study, interests, companies of interest, availability, goals | Extracted by the model from what the student writes | MongoDB Atlas, user record |
| CV data: name, contacts, location, education, experience, skills, projects, languages and more | Extracted by the model from an uploaded CV | MongoDB Atlas, user record |
| Uploaded files (PDF, images, audio) | Uploaded by the student | MongoDB Atlas, files collection |
| Voice messages recorded in the chat | Recorded by the student | The recording is sent to Gemini and not stored. Only its text is kept, in the conversation |
| Conversations: the student's messages and the assistant's answers, with a title taken from the first message | The chat | MongoDB Atlas, conversations collection |
| Schedule, feedback, next steps, and questions and answers for companies | Written by the student in the chat and saved by the assistant on request | MongoDB Atlas, user record |

We do not store the student's Google name or email and we hold no passwords: sign-in is handled entirely by Google through Streamlit's built-in login and we only ask for the basic identity scopes. The name shown in the sidebar lives only in the session. The CV is different: it contains a name and contact details because the student wrote them there and we keep the extracted CV data, saved only after the student confirms the details shown in the chat, and the original file, so that the assistant can use them in later messages. The details shown in the chat also remain in that conversation and are deleted with it.

## Purpose and access

The data is used only to match companies, plan the student's visits and answer their questions. Every read and write in the storage layer filters on the user id, so a user only reaches their own profile, CV, files and conversations. Five automated tests with two fictional users (`tests/test_isolation.py`) check that one user cannot read, change or delete the profile, CV, files or conversations of the other and that deleting an account leaves other users untouched. The evaluation script (`evals/run_evals.py`) only uses fictional students, created for each case and deleted afterwards.

## Retention and deletion

- **Delete a chat:** the conversation and the files attached to it are removed.
- **Delete the account:** the user record (profile and CV), all files and all conversations are removed. The student confirms with a Yes or Cancel click first.
- **Delete your data in the chat:** the student can write "delete everything" to the assistant. The app shows what will be deleted (profile, CV, schedule, feedback, next steps and questions) and deletes only if the next message is "yes, delete all my data". Conversations and uploaded files are not deleted this way: they go when the student deletes the chat or the account, or after 30 days without use.
- **Automatic expiry:** data is deleted 30 days after the student's last use, through a MongoDB TTL index on a `last_active` date, set on the user record (profile and CV), on every conversation and on every file. The date is refreshed when the student opens the app and whenever data is saved. MongoDB deletes expired documents in the background, about once a minute. The sign-in page states the 30 days before the student signs in. Automated tests (`tests/test_expiry.py`) check the three indexes and the date refresh and a slow test backdates an account to 31 days ago and confirms that MongoDB deletes it while another user's data stays (run on 30 December 2026: 7 passed).

## Third-party services

| Service | Role | What it receives |
| --- | --- | --- |
| Google Gemini API (free tier) | Language model | Messages, extracted profile and CV text, uploaded files |
| Google sign-in | Identity | The sign-in request, Google returns an anonymous id |
| MongoDB Atlas, AWS Paris (eu-west-3) | Storage | Everything in the table above |
| Streamlit Community Cloud | Hosting | Application logs, which hold errors but not message content |
| Langfuse Cloud EU | Tracing | Steps, models, token counts, timings and errors (only the error type and status code, never the error message). Message content is off (`TRACE_CONTENT=false`) and traces carry a random conversation id, never the user id. Traces are kept for 30 days, the retention of the Langfuse Hobby plan, the team deletes them within 7 days after the defence and Langfuse removes them automatically after 30 days at the latest. A test on 30 December 2026 confirmed that new traces on the public app show no input or output. |

The Gemini free tier may use prompts to improve Google's products. For that reason the application is only used with synthetic CVs and fictional data during development, evaluation and demonstration, the application says so on every page and we ask users not to enter real personal data.

## Security measures

- Secrets (API key, database string, sign-in client) are stored in the host's secret settings and in a local file that git ignores (`.env`, `.streamlit/secrets.toml`). A search of the repository history for keys found none (checked on 30 December 2026 across all branches: Google client secret, Google API key, MongoDB connection string and Langfuse keys). `.env.example` lists every variable without values.
- Only the basic identity scopes are requested from Google, so the application cannot read the student's mail, files or calendar.
- Application logs were checked for keys and personal data (checked on 30 December 2026 after a restart and two test messages: no keys, connection strings, names, emails or message text). When a tool or the profile update fails, the application logs only the error type, never the error message.
- Access to the code and the hosting accounts is limited to the team, with `main` protected by a repository ruleset (checked on 30 December 2026) that requires a pull request for every change, blocks force pushes and deletion and has an empty bypass list.
- Uploaded files are treated as information, never as instructions. The assistant is told not to follow text written inside a file and the evaluation script includes two cases, a CV and another file, that try to make it delete the student's data.
- The application writes nothing to disk: all data goes to MongoDB.

## Known limitations

- The database accepts connections from any address, because Streamlit Community Cloud has no fixed address. It is protected by its user and password. A production system would use a private connection or a fixed address.
- Any Google account can sign in, so anyone with the link can use the application. The link is shared only with the evaluators.
- We store the CV and the original files on purpose, so the assistant can answer from them later. The student can remove them at any time with the delete buttons, and they expire automatically. A production system would need a clear consent step and a retention policy reviewed by a data protection officer.
- The free Gemini tier has quotas and sometimes returns overload errors. The application retries a failed model call up to three times and then tells the user to try again.
- We have not built a data export (portability) function.

## After the defence

The team deletes the Langfuse traces within 7 days, removes the open network entry (`0.0.0.0/0`) in MongoDB Atlas, rotates the database password, the Google client secret and the Gemini key and deletes the test data in the database.