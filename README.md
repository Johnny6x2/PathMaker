```bash
git clone https://github.com/Johnny6x2/PathMaker.git
cd PathMaker
uv sync --locked
```

### 2. Fill in `.env`

```bash
cp .env.example .env
```

Open `.env` and fill in `GOOGLE_API_KEY` and `MONGODB_URI`. In Atlas, **Connect > Drivers** gives the connection string. Put your database user's password in it, and allow your IP address in **Network Access**. The Langfuse keys are optional: without them tracing is off and the app still works.

### 3. Set up the Google sign-in

1. In the [Google Cloud console](https://console.cloud.google.com/apis/credentials), create an **OAuth client ID** of type **Web application**. If Google asks you to configure the consent screen first, do that and add your own account as a test user.
2. Under **Authorized redirect URIs**, add `http://localhost:8501/oauth2callback`.
3. Create the file `.streamlit/secrets.toml` with your own values:

```toml
[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "a long random text"
client_id = "your client id"
client_secret = "your client secret"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

This command creates a good `cookie_secret`:

```bash
uv run python -c "import secrets; print(secrets.token_hex(32))"
```

Git ignores both `.env` and `.streamlit/secrets.toml`. Never commit them.

### 4. Add the companies

The app reads the companies from the database, which is empty in a new cluster. This command adds the 20 fictional companies in `scripts/companies.json`:

```bash
uv run python scripts/seed_companies.py
```

You can run it again at any time: it updates the companies instead of repeating them. To change or add a company, edit the file and run the command again.

### 5. Check and run

```bash
uv run python check_setup.py
uv run streamlit run app.py
```

The first command checks the packages, the Gemini key and the database, and says what is missing. The second opens the app at http://localhost:8501.

## Deployment

The app runs on [Streamlit Community Cloud](https://share.streamlit.io), from the `main` branch and the file `app.py`. Every merge to `main` updates it. Streamlit installs the exact versions in `uv.lock`.

To deploy your own copy:

1. In Streamlit Community Cloud, create an app from your repository, with the branch `main`, the file `app.py` and Python 3.12.
2. In the app's settings, open **Secrets** and paste the block below with your own values. The first group must stay above `[auth]`.
3. In the Google Cloud console, add `https://<your-app>.streamlit.app/oauth2callback` to the authorized redirect URIs.
4. In Atlas, allow access from anywhere (`0.0.0.0/0`), because Streamlit has no fixed address. The database is still protected by its user and password.

```toml
GOOGLE_API_KEY = "..."
MONGODB_URI = "mongodb+srv://..."
LANGFUSE_PUBLIC_KEY = "pk-lf-..."
LANGFUSE_SECRET_KEY = "sk-lf-..."
LANGFUSE_TRACING_ENVIRONMENT = "production"
TRACE_CONTENT = "false"

[auth]
redirect_uri = "https://<your-app>.streamlit.app/oauth2callback"
cookie_secret = "..."
client_id = "..."
client_secret = "..."
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

An app that nobody opens for some time goes to sleep. Open it and wait a moment for it to wake up.

## Tests and evaluation

```bash
uv run pytest
uv run ruff check .
```

The tests never call Gemini. The ones that need a database use a temporary one, which is deleted at the end, and are skipped when `MONGODB_URI` is not set. GitHub Actions runs both commands on every pull request and after each merge to `main`.

```bash
uv run python evals/run_evals.py
```

This sends 20 test conversations to the real model, twice, and checks what the agent did, for example that nothing is saved before the student says yes. It needs the Gemini key, the database and the companies from the setup. It waits between requests to respect the free tier, so it takes several minutes. At the end of each set it prints how many passed, and it starts with the date and the model used. We run it by hand, not in GitHub Actions.

## Tracing

With the two Langfuse keys set, each message creates one trace in [Langfuse](https://langfuse.com), with every model call and every tool call inside it.

- **We do not record what people write.** `TRACE_CONTENT` is `false` by default and in the live app, so traces keep only the steps, times, token counts and types of error. We set it to `true` only on our own computers, with invented data.
- **Traces do not identify the student.** They carry a random conversation id, never the user's id, name or email.
- **Traces are deleted** after 30 days, the limit of the free Langfuse plan. We delete them ourselves within 7 days after the project's defence.

[docs/COMPLIANCE.md](docs/COMPLIANCE.md) explains how the app handles personal data.

## Project structure

```
app.py               the web page
check_setup.py       checks that the installation is complete
pathmaker/
  agent.py           handles one message: profile, CV, tools and answer
  prompts.py         the instructions given to the model
  llm.py             the only file that calls Gemini, and the tool loop
  documents.py       reads and corrects the CV
  tools.py           most of the tools the agent can use
  schemas.py         the structures the model's answers must follow
  store.py           reads and saves the data
  db.py              the MongoDB connection
  tracing.py         the only file that uses Langfuse
  config.py          all the settings
tests/               automated tests
evals/               test conversations with the real model
scripts/             the fictional companies, and the command that adds them to the database
docs/                architecture, tools and personal data
.github/workflows/   the checks that GitHub runs
```

## Credits

- `config.py` and `check_setup.py` started from the template provided in the Capstone Project course.
- The Langfuse settings in `config.py` and the setup in `tracing.py` are based on the course's reference project, [expense-agent](https://github.com/mb-cardoso/expense-agent) (MIT license).

Team: Gustavo Franco, João Marques, Juan Mendes and Diogo Gonçalves.