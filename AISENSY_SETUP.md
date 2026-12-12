# AiSensy tracking setup

Implemented: WhatsApp view in the local and Streamlit dashboards; actual response times, Pending/Replied and conversation history; authenticated message-event ingestion, duplicate handling, chronological matching and automatic-reply exclusion. These functions are tested with synthetic events. No live AiSensy account has been connected.

## Save the key

Add `AISENSY_API_KEY=...` to local `.env`, or `AISENSY_API_KEY = "..."` in Streamlit Secrets. A WEBHOOK_TOKEN has been generated in local `.env`; this is separate from the provider API key. Do not publish either secret.

**The API key is stored for a future verified history/API connection. It is not currently sent to AiSensy or used to fetch history.** No supported message-history endpoint, authentication scheme, pagination contract, or staff-reply payload has been confirmed for this account. The app explicitly says "Awaiting event setup" rather than treating a saved key as a working integration.

## Required AiSensy details

Obtain API/webhook documentation and actual incoming-message, manually sent staff-reply, and automatic-reply JSON examples (redact customer text/phone numbers and secrets). We need stable message IDs, customer/conversation ID, timestamps, direction, agent identity, and human-versus-automated classification. Delivery/read status notifications alone cannot measure staff response time. Confirm webhook availability on the account's plan.

`AISENSY_MAPPING_JSON` maps our normalized fields to your real payload paths. It supports paths, explicit constants and enumerated value transformations. An illustrative mapping for a **synthetic event**, not AiSensy's actual schema, is:

```json
{"id":"id","conversation":"conversation","customer":"customer","timestamp":"timestamp","direction":{"path":"direction","values":{"incoming":"inbound","outgoing":"outbound"}},"agent":"agent","automated":"automated","text":"text"}
```

Set constants only where the provider contract guarantees them; never mark all outgoing events as human. Missing/unknown fields and delivery statuses are rejected. Different incoming/outgoing schemas or batched events may require adapting the mapping after real samples are available.

## Webhook receiver

The local server already accepts `POST /api/webhooks/aisensy`. It is not publicly accessible while stopped or bound to localhost.

For Streamlit deployment, run **a separate receiver service**:

```sh
pip install -r requirements-webhook.txt
gunicorn webhook_receiver:application --bind 0.0.0.0:8000
```

Set DATABASE_URL to the same PostgreSQL database as Streamlit, WEBHOOK_TOKEN to a long random token, and AISENSY_MAPPING_JSON to the verified mapping. The receiver requires `Authorization: Bearer <WEBHOOK_TOKEN>` and an HTTPS reverse proxy/platform. AiSensy must support sending that header; if it requires signature authentication instead, implement its documented verification scheme first. Never disable authentication to make delivery work.

Streamlit itself does not expose this receiver route. The receiver must be available when AiSensy sends events, including while the dashboard is closed. Free sleeping hosts can miss deliveries; no claim of continuous capture is made until delivery and retry behavior are verified. Receiver startup does not start mailbox syncing or reset an in-progress email analysis.

Use Refresh WhatsApp records (Streamlit), or select WhatsApp again locally, to read captured records. Analyze emails remains email-only. No WhatsApp messages are sent by this app.
