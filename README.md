For **Streamlit + PostgreSQL deployment**, see [DEPLOY_STREAMLIT.md](DEPLOY_STREAMLIT.md). The hosted entry point is `streamlit_app.py`; `app.py` remains the local HTTP server.

# On-demand email analysis

The dashboard reads saved data when opened. Click **Analyze emails** to check all configured Inbox and Sent folders, import changes, and update reply times. It shows each mailbox’s progress and the last analysis result. Failed mailboxes do not stop the remaining accounts; click Analyze again to retry. No mailbox polling or alert emails run automatically. Repeated clicks while a job is running reuse that job. Analysis status and results persist in SQLite; a server restart marks an unfinished job interrupted so it can be retried safely.

Run `python3 app.py` when you want to use the tracker. Keep the server running until analysis completes; it can be stopped afterward. Reply time uses original email timestamps, even when analysis happens later. Messages must remain accessible in Inbox/Sent. The dashboard polls local progress only while an analysis is active.

The previous setup reference below includes legacy SLA/alert capabilities; those are not part of the current simple email interface or its on-demand workflow.

# Riverwood customer response monitor

Standalone dashboard + Python backend + SQLite. No n8n, package installation, or external database required. Python 3.9+ with timezone data is required. This is a monitoring application: the team continues replying in AiSensy and email. It does not send customer replies.

## Start locally

```sh
python3 app.py
```

Open http://localhost:8080. On first launch, the app writes a private dashboard access token to `data/local-access-token.txt`; paste its contents into the login screen. It changes at each restart unless ADMIN_TOKEN is set. Use “View sample data” to explore fictional data without contaminating live records. Sample records never trigger email alerts.

## Configure live accounts

Copy `.env.example` to `.env` and `config.example.json` to `config.json`. Set long random ADMIN_TOKEN and WEBHOOK_TOKEN values. Generate each with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Keep `.env`, `config.json`, and `data/` private and out of version control.

### MilesWeb mailboxes

Get the actual IMAP server, port, password/app-password, and Sent folder name from your hosting panel. Each CRM and shared info mailbox must be authorized. Add each mailbox to the `mailboxes` array in `config.json`:

```json
{
  "email": "info@your-domain.example",
  "host": "mail.your-domain.example",
  "port": 993,
  "password_env": "MAILBOX_INFO_PASSWORD",
  "sent_folder": "Sent",
  "agent": "Shared info inbox",
  "since": "2026-12-07"
}
```

Set `MAILBOX_INFO_PASSWORD=...` in `.env`. Use a separate variable for each mailbox. Restart after changing environment credentials or mailbox configuration. On-demand analysis checks accounts using TLS and read-only IMAP; it does not mark messages read. The configured `since` date bounds the initial import; set the date explicitly before first live sync. Failed syncs appear in the analysis results and retry on the next Analyze click. UID checkpoints persist across restarts; UIDVALIDITY changes trigger a bounded rescan.

Email replies match by Message-ID, In-Reply-To and References, not by guessed subject lines. Replies must be saved into a monitored Sent folder. A shared login alone cannot identify the individual human sender: use individual sender mailboxes or explicit assignment. Auto-Submitted and X-Autoreply headers identify automatic replies; other mail-system conventions may need an adapter. Messages with missing/invalid dates stop that folder's sync rather than silently producing incorrect metrics. A sent message whose original incoming message predates the import window will not produce a measurable query.

### AiSensy: integration pending account verification

Account: Riverwood India 1055; verified; BASIC (user supplied). We have NOT confirmed that this subscription exposes the events required for monitoring. A template-sending API key is insufficient for response tracking.

Ask AiSensy support:

> Can Riverwood India 1055 on BASIC receive incoming customer message and manually sent agent reply webhooks? We need message ID, conversation/customer identifier, timestamp, agent ID/name, and human-versus-automated classification. Please provide actual JSON samples, supported authentication options, event types, and the plan/add-on required if unavailable on BASIC.

The endpoint is `POST /api/webhooks/aisensy`, authenticated with `Authorization: Bearer <WEBHOOK_TOKEN>`. It rejects events until an explicit `aisensy_fields` adapter is configured. The provider must support this header, or its documented signature authentication must be implemented before connection. Do not put secrets in URLs or disable authentication.

`aisensy_fields` maps normalized field names to dot-separated JSON paths. Configure only after obtaining real payloads. Required values are `id`, `conversation`, `customer`, `direction` (inbound/outbound), `timestamp` (ISO timezone or Unix epoch), `agent`, and `automated` (boolean). `text` and `project` are optional. Provider-specific direction enums or automation classifications require adapting `mapped_event`; there is deliberately no guessed AiSensy schema. Channel is fixed to whatsapp. Confirm both inbound and human outbound events with live tests before relying on WhatsApp SLA numbers.

For a trusted custom integration, `POST /api/events` accepts the following normalized event with the ADMIN_TOKEN. Duplicate IDs are ignored per channel:

```json
{
  "id": "provider-unique-message-id",
  "channel": "whatsapp",
  "conversation": "+919999999999",
  "customer": "Customer name",
  "direction": "inbound",
  "timestamp": "2026-12-07T10:00:00+05:30",
  "agent": "CRM name",
  "automated": false,
  "text": "Please share my payment receipt",
  "project": "Riverwood"
}
```

### SLA, team and alerts

Use SLA settings for WhatsApp/email deadlines, timezone, working weekdays, holidays, office hours, escalation threshold and CRM names. Defaults: Asia/Kolkata, Monday–Saturday 09:00–18:00, WhatsApp 30 minutes, email 60 minutes, escalation 120 minutes. Confirm these with management. Overnight office shifts are not supported.

A response cycle begins at the first unanswered human inbound message. Additional customer messages and automated greetings do not reset or stop the timer. The next human outbound reply ends the cycle; a later inbound message starts a new one. Calendar intervals are intersected with business hours; historical metrics recalculate when SLA settings change. Breaches include late replies and overdue pending queries. Assignment changes affect pending query ownership; answered queries retain their actual responding agent. View a conversation to set its CRM/project.

For manager escalation delivery configure SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM and MANAGER_EMAIL. SMTP requires STARTTLS. Each unanswered live cycle crossing the escalation threshold sends one email, recorded after successful delivery; failed deliveries retry. A crash after send and before recording can cause a duplicate. Dashboard overdue indicators work without SMTP. No separate staff reminder, daily emailed digest, or customer message sending is implemented. CSV exports and the team screen provide on-demand reports.

## Deployment

Use a persistent VM/container with outbound IMAP TLS (993) and SMTP STARTTLS (587), Python and timezone data. Run one application process under a service manager, set stable tokens, persist and back up `data/`, and place a TLS reverse proxy in front. Bind to 127.0.0.1 behind a same-host proxy; use HOST=0.0.0.0 only on a protected container/private network. Publish `/api/webhooks/aisensy` over HTTPS once payload/authentication are validated. Do not expose the raw Python HTTP server directly to the internet; it is a minimal application server and needs proxy rate limits, request timeouts and TLS. All dashboard/API access uses one management token; per-user accounts and granular roles are not implemented.

Sites hosting uses HTTP-based connections and cannot run this direct IMAP worker, so this app is provided in the local project for a suitable server. Real mailbox authentication, AiSensy ingestion, SMTP delivery and production hosting require your account details and have not yet been verified.

## Verify

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
node --check static/app.js
```

Tests cover deduplication, follow-up cycles, bot exclusion, event ordering, business hours/holidays, channel isolation, demo isolation and input validation.
