# Riverwood Email Tracker

Simple email tracking for Info, Priti and Santosh. Open the dashboard directly, click **Analyze emails**, and select an email to see the message and replies. No application token or login is required: anyone with access to the app can read its tracked emails and run analysis.

- Incoming messages and Sent-folder replies are matched using email threading headers.
- Pending messages show no reply duration; replied messages show actual elapsed time.
- Each record shows the receiving mailbox.
- No background mailbox polling. Analyze checks for changes on demand.
- `ai@riverwoodindia.com` is no longer tracked. Its existing local history is retained but excluded from the dashboard; copies received by another active mailbox remain visible.

## Run locally

```sh
python3 app.py
```

Open http://127.0.0.1:8080. Local settings are in `config.json`; passwords are read from `.env`. Keep both files and `data/` out of GitHub. Stop the server after analysis finishes if you do not need it running.

## Streamlit + PostgreSQL

See [DEPLOY_STREAMLIT.md](DEPLOY_STREAMLIT.md). Deploy `streamlit_app.py`, add DATABASE_URL, MAILBOXES_JSON and the three mailbox passwords to Streamlit Secrets. `.streamlit/secrets.example.toml` contains the template.

## Google Sheet copy (optional)

After each **Analyze emails** run, every saved email is also written to a Google Sheet. New emails are added; when a pending email gets a reply, its row is updated. The database remains the source of truth.

1. Create a Google Sheet, then open **Extensions > Apps Script** and replace the code with `google_sheet/Code.gs`.
2. Set `SECRET` in the script to a long random value and save.
3. **Deploy > New deployment > Web app**. Execute as: **Me**. Who has access: **Anyone**. Authorize it and copy the URL ending in `/exec`.
4. Set `SHEET_WEBHOOK_URL` (that URL) and `SHEET_WEBHOOK_SECRET` (the same secret) in `.env` locally, or in Streamlit Secrets. Restart the app.

The first run also copies emails already in the database. You can add your own columns to the right of the tracker's columns. Edits inside the tracker's columns are overwritten. After changing the script, use **Manage deployments > Edit > New version** to keep the same URL. The sheet contains full email text, so limit who it is shared with.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -q
```
