# Deploy Riverwood Email Tracker on Streamlit

The app is prepared for Streamlit Community Cloud with an external PostgreSQL database. It is not published yet. Mailbox access from Streamlit must be tested after deployment; successful access from your computer does not prove cloud-network access.

## 1. Create the database

Create a Neon project at https://console.neon.tech and copy its PostgreSQL connection string with `sslmode=require`. Choose the free plan if that is your preference. Keep one dedicated database for this tracker. Add the connection string privately to the existing local `.env`:

```env
DATABASE_URL=postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require
```

The app creates the necessary tables. Do not paste the database password into chat or commit it to GitHub. Without DATABASE_URL, the Streamlit interface refuses to run rather than saving data to temporary cloud disk. The existing local server still supports SQLite when DATABASE_URL is absent.

## 2. Preserve existing tracking history

Stop the local server and do not run Analyze in the cloud during import. From this project folder:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/migrate_to_postgres.py
```

The import reads the local database without changing it. It preserves emails, reply associations, receiving mailboxes, import checkpoints, and analysis results. Existing cloud rows are left unchanged; rerunning is safe. Mailbox analysis is incremental afterward. Alternatively, a new empty database can import messages still present in Inbox and Sent from 1 December 2026 using Analyze.

## 3. Put only application files in GitHub

Use a private repository. Upload/commit these files:

- `streamlit_app.py`, `app.py`, `database.py`, `sheet.py`
- `email_categories.py`, `email_categories.json`
- `requirements.txt`, `config.example.json`, `.gitignore`
- `.streamlit/config.toml`, `.streamlit/secrets.example.toml`
- Optional: documentation, `scripts/`, `tests/`, `static/`

Never upload `.env`, `config.json`, `data/`, `.venv/`, or `.streamlit/secrets.toml`. The ignore rules cover these, but manually uploading a file bypasses Git ignore rules.

## 4. Deploy

At https://share.streamlit.io create an app using your GitHub repository:

- Main file: `streamlit_app.py`
- Python version: **3.12**
- Advanced settings / Secrets: paste `.streamlit/secrets.example.toml`, replacing every placeholder.

The app has direct access with no token login. Anyone allowed to open the app can view tracked emails and run Analyze. Enter the PostgreSQL DATABASE_URL and the Info, Priti, and Santosh mailbox passwords. MAILBOXES_JSON already defines the three accounts and the 1 December 2026 import start date. Do not add SMTP credentials: this app only reads email. Choose private app access in Streamlit if available for your account, to restrict who can open it.

After deployment, log in and click **Analyze emails**. Confirm each of the three mailboxes shows Updated, inspect receiving-mailbox names and matched reply times, then reboot the app and confirm saved history remains. If IMAP port 993 is blocked by the hosting network or MilesWeb, cloud analysis will show a failure and the network restriction must be resolved; do not disable TLS verification.

## Local Streamlit preview

Once DATABASE_URL is configured:

```sh
.venv/bin/streamlit run streamlit_app.py
```

Alternatively use `.streamlit/secrets.toml` locally (copy the example and replace placeholders). Secrets override local environment values in the Streamlit app. Restart after changing credentials.

## Behavior and limits

- No automatic email polling or customer email sending. Only Analyze connects to mailboxes.
- The page checks analysis progress every two seconds only during an active job.
- Pending emails show a dash for actual reply time; answered emails show elapsed hours/minutes/seconds.
- Records are deduplicated. Incoming copies in more than one monitored mailbox list all known receiving mailboxes.
- The app has no application login and uses a single app process. Do not deploy multiple replicas or run local and hosted analysis concurrently against the same database; analysis locks are process-local.
- Keep the app active until Analyze completes. If a host restart interrupts it, the next app initialization marks it interrupted and you can retry. Completed imports and checkpoints persist.
- Forwarded replies without original threading headers cannot reliably be matched. Replies must remain in a monitored Sent folder.

Official deployment instructions: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy
Secrets: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management
