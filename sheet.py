"""Copies saved emails to a Google Sheet through an Apps Script web app."""
import json
import os
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

# Keep in the same order as HEADERS in google_sheet/Code.gs. The ID must stay first.
COLUMNS = ('ID', 'Direction', 'Customer', 'Category', 'Subject', 'Message', 'Received by', 'Handled by',
           'Date', 'Status', 'Replied at', 'Reply time (minutes)')
BATCH = 200


def enabled():
    return bool(os.getenv('SHEET_WEBHOOK_URL'))


def build_rows(events, queries, timezone):
    """One row per saved email; status and reply time go on the email that was answered."""
    zone = ZoneInfo(timezone)
    local = lambda value: datetime.fromisoformat(value).astimezone(zone).strftime('%Y-%m-%d %H:%M:%S') if value else ''
    by_id = {q['id']: q for q in queries}
    rows = []
    for e in events:
        q = by_id.get(e['id'])
        subject, _, message = e['text'].partition('\n')
        if q:
            status = 'Replied' if q['reply_at'] else 'Pending'
        elif e['automated']:
            status = 'Automatic'
        else:
            status = 'Sent' if e['direction'] == 'outbound' else 'Follow-up'
        rows.append([e['id'], 'Received' if e['direction'] == 'inbound' else 'Sent', e['customer'], e['category'],
                     subject, message, ', '.join(e['mailboxes']) if e['direction'] == 'inbound' else '',
                     q['agent'] if q else e['agent'], local(e['timestamp']), status,
                     local(q['reply_at']) if q else '',
                     round(q['elapsed_seconds'] / 60, 2) if q and q['reply_at'] else ''])
    return rows


def push(rows):
    """Send every row; the script updates known IDs, so a failed run is repaired by the next one."""
    for start in range(0, len(rows), BATCH):
        body = json.dumps({'secret': os.getenv('SHEET_WEBHOOK_SECRET', ''), 'columns': COLUMNS,
                           'rows': rows[start:start + BATCH]}).encode()
        request = urllib.request.Request(os.environ['SHEET_WEBHOOK_URL'], data=body,
                                         headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=120) as response:
            # Apps Script reports its own errors as HTTP 200, sometimes as an HTML page.
            result = json.loads(response.read())
        if not result.get('ok'):
            raise ValueError('Sheet rejected the update')
