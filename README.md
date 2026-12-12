# Riverwood Email Tracker

Simple email tracking for Info, Priti and Santosh. Open the dashboard directly, click **Analyze emails**, and select an email to see the message and replies. No application token or login is required: anyone with access to the app can read its tracked emails and run analysis.

- Incoming messages and Sent-folder replies are matched using email threading headers.
- Pending messages show no reply duration; replied messages show actual elapsed time.
- Each record shows the receiving mailbox.
- No background mailbox polling. Analyze checks for changes on demand.
- `ai@riverwoodindia.com` is no longer tracked. Its existing local history is retained but excluded from the dashboard; copies received by another active mailbox remain visible.
- WhatsApp integration has been removed.

## Run locally

```sh
python3 app.py
```

Open http://127.0.0.1:8080. Local settings are in `config.json`; passwords are read from `.env`. Keep both files and `data/` out of GitHub. Stop the server after analysis finishes if you do not need it running.

## Streamlit + PostgreSQL

See [DEPLOY_STREAMLIT.md](DEPLOY_STREAMLIT.md). Deploy `streamlit_app.py`, add DATABASE_URL, MAILBOXES_JSON and the three mailbox passwords to Streamlit Secrets. `.streamlit/secrets.example.toml` contains the template. Previous ADMIN_TOKEN and AiSensy secrets are unused and can be removed from cloud settings.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -q
```
