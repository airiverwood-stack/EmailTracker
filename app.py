"""Riverwood response monitor. Python standard library only; no n8n."""
import csv
import hashlib
import hmac
import imaplib
import io
import json
import os
import re
import secrets
import smtplib
import sheet
from database import Connection
from email_categories import classify_sender
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
for line in (ROOT / '.env').read_text().splitlines() if (ROOT / '.env').exists() else []:
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        k, v = line.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip().strip('\"\''))
DB = os.getenv('DATABASE_PATH', str(ROOT / 'data/riverwood.sqlite3'))
CONFIG = Path(os.getenv('CONFIG_PATH', str(ROOT / 'config.json')))
DEFAULT = json.loads((ROOT / 'config.example.json').read_text())
LOCK = threading.RLock()
ANALYSIS_LOCK = threading.Lock()
RECONNECT_WAITS = (5, 15, 30)  # Seconds before each reconnect to a mail server.
HEALTH = {'email': {}, 'worker': 'On demand'}


def config():
    cfg = json.loads(CONFIG.read_text()) if CONFIG.exists() else json.loads(json.dumps(DEFAULT))
    if os.getenv('MAILBOXES_JSON'):
        cfg['mailboxes'] = json.loads(os.environ['MAILBOXES_JSON'])
    cfg['mailboxes'] = [m for m in cfg['mailboxes'] if m['email'].lower() != 'ai@riverwoodindia.com']
    return cfg


def connect():
    return Connection(DB, os.getenv('DATABASE_URL', ''))


def init_db(reset_interrupted=True):
    if not os.getenv('DATABASE_URL'):
        Path(DB).parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS analysis_state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events (
          id TEXT PRIMARY KEY, channel TEXT NOT NULL, conversation TEXT NOT NULL,
          customer TEXT NOT NULL, direction TEXT NOT NULL, timestamp TEXT NOT NULL,
          agent TEXT NOT NULL, text TEXT NOT NULL, automated INTEGER NOT NULL,
          project TEXT NOT NULL DEFAULT '', demo INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS event_thread ON events(channel, conversation, timestamp);
        CREATE TABLE IF NOT EXISTS event_mailboxes (event_id TEXT, mailbox TEXT, PRIMARY KEY(event_id, mailbox));
        CREATE TABLE IF NOT EXISTS mail_refs (message_id TEXT PRIMARY KEY, conversation TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cursors (mailbox TEXT, folder TEXT, validity TEXT, uid INTEGER,
          PRIMARY KEY(mailbox, folder));
        CREATE TABLE IF NOT EXISTS alerts (query_id TEXT PRIMARY KEY, delivered_at TEXT);
        CREATE TABLE IF NOT EXISTS assignments (conversation TEXT PRIMARY KEY, agent TEXT, project TEXT);
        ''')
        row = db.execute('SELECT payload FROM analysis_state WHERE id=1').fetchone()
        if row and reset_interrupted:
            previous = json.loads(row[0])
            if previous.get('running'):
                previous.update(running=False, status='Interrupted; click Analyze emails to resume')
                db.execute('UPDATE analysis_state SET payload=? WHERE id=1', (json.dumps(previous),))


def instant(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 1e12 else value, timezone.utc)
    dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('timestamp must include a timezone')
    return dt.astimezone(timezone.utc)


def minutes(start, end, cfg):
    start, end = instant(start), instant(end)
    if end <= start:
        return 0.0
    tz = ZoneInfo(cfg['timezone'])
    day = start.astimezone(tz).date()
    last = end.astimezone(tz).date()
    total = 0
    while day <= last:
        if day.weekday() in cfg['working_days'] and day.isoformat() not in cfg['holidays']:
            left = datetime.combine(day, datetime.strptime(cfg['work_start'], '%H:%M').time(), tz).astimezone(timezone.utc)
            right = datetime.combine(day, datetime.strptime(cfg['work_end'], '%H:%M').time(), tz).astimezone(timezone.utc)
            total += max(0, (min(end, right) - max(start, left)).total_seconds())
        day += timedelta(days=1)
    return round(total / 60, 2)


def ingest(event, demo=False):
    required = ['id', 'channel', 'conversation', 'customer', 'direction', 'timestamp']
    if any(not isinstance(event.get(k), (str, int, float)) or not str(event[k]).strip() for k in required):
        raise ValueError('Required fields: ' + ', '.join(required))
    if event['channel'] not in ('email', 'whatsapp') or event['direction'] not in ('inbound', 'outbound'):
        raise ValueError('Invalid channel or direction')
    ts = instant(event['timestamp'])
    if ts > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError('Future event timestamp rejected')
    if ts.year < 2000:
        raise ValueError('Invalid event year')
    if not isinstance(event.get('automated', False), bool):
        raise ValueError('automated must be a boolean')
    identity = ('demo:' if demo else '') + event['channel'] + ':' + str(event['id'])
    with LOCK, connect() as db:
        cur = db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING', (
            identity, event['channel'], str(event['conversation']), str(event['customer']),
            event['direction'], ts.isoformat(), str(event.get('agent', 'Unassigned')),
            str(event.get('text', ''))[:20000], int(event.get('automated', False)),
            str(event.get('project', '')), int(demo)))
        saved = bool(cur.rowcount)
        if event.get('mailbox'):
            db.execute('INSERT INTO event_mailboxes VALUES (?,?) ON CONFLICT DO NOTHING', (identity, str(event['mailbox']).lower()))
        return saved


def snapshot(demo=False):
    cfg = config()
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        events = [dict(r) for r in db.execute('SELECT * FROM events WHERE demo=? ORDER BY timestamp,id', (int(demo),))]
        assignments = {r['conversation']: dict(r) for r in db.execute('SELECT * FROM assignments')}
        receiving = {}
        for r in db.execute('SELECT event_id,mailbox FROM event_mailboxes ORDER BY mailbox'):
            receiving.setdefault(r['event_id'], []).append(r['mailbox'])
    threads, queries = {}, []
    for e in events:
        original_mailboxes = receiving.get(e['id'], [])
        if original_mailboxes and all(m == 'ai@riverwoodindia.com' for m in original_mailboxes):
            continue
        e['mailboxes'] = [m for m in original_mailboxes if m != 'ai@riverwoodindia.com']
        key = e['channel'] + ':' + e['conversation']
        thread = threads.setdefault(key, {'history': [], 'pending': None})
        thread['history'].append(e)
        if e['direction'] == 'inbound' and not e['automated']:
            if thread['pending'] is None:
                q = dict(e, key=key, reply_at=None, responder='', history=thread['history'])
                queries.append(q)
                thread['pending'] = q
        elif e['direction'] == 'outbound' and not e['automated'] and thread['pending']:
            thread['pending']['reply_at'] = e['timestamp']
            thread['pending']['responder'] = e['agent']
            thread['pending'] = None
    for q in queries:
        q['category'] = classify_sender(q['customer'])
        q['elapsed_seconds'] = max(0, round((instant(q['reply_at'] or now) - instant(q['timestamp'])).total_seconds()))
        q['minutes'] = minutes(q['timestamp'], q['reply_at'] or now, cfg)
        q['limit'] = cfg['sla'][q['channel']]
        q['breached'] = q['minutes'] >= q['limit']
        q['status'] = 'Replied' if q['reply_at'] else 'Overdue' if q['breached'] else 'Pending'
        assignment = assignments.get(q['key'], {})
        q['agent'] = q['responder'] or assignment.get('agent') or q['agent']
        q['project'] = assignment.get('project') or q['project']
    queries.reverse()
    replied = [q for q in queries if q['reply_at']]
    return {'queries': queries, 'stats': {
        'total': len(queries), 'pending': sum(not q['reply_at'] for q in queries),
        'breached': sum(q['breached'] for q in queries),
        'average': round(sum(q['minutes'] for q in replied) / len(replied), 1) if replied else None},
        'config': {k: v for k, v in cfg.items() if k not in ('mailboxes', 'aisensy_fields')},
        'analysis': analysis_status(), 'health': HEALTH, 'demo': demo, 'updated_at': now,
        'mailboxes': [m['email'] for m in cfg['mailboxes']]}


def sync_sheet():
    data = snapshot()
    with connect() as db:
        events = [dict(r) for r in db.execute('SELECT * FROM events WHERE demo=0 ORDER BY timestamp,id')]
        receiving = {}
        for r in db.execute('SELECT event_id,mailbox FROM event_mailboxes ORDER BY mailbox'):
            receiving.setdefault(r['event_id'], []).append(r['mailbox'])
    included = []
    for e in events:
        saved = receiving.get(e['id'], [])
        e['mailboxes'] = [m for m in saved if m != 'ai@riverwoodindia.com']
        if saved and not e['mailboxes']:
            continue  # Same exclusion as the dashboard.
        e['category'] = classify_sender(e['customer'])
        included.append(e)
    sheet.push(sheet.build_rows(included, data['queries'], data['config']['timezone']))


def email_date(msg):
    """Date header, or the newest Received header when the sender's date is unusable."""
    received = [str(v).rpartition(';')[2].strip() for v in msg.get_all('Received', [])[:1]]
    for value in [str(msg.get('Date', ''))] + received:
        try:
            date = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            continue
        # A "-0000" zone is parsed without a timezone; RFC 5322 defines it as UTC.
        date = date if date.tzinfo else date.replace(tzinfo=timezone.utc)
        if date.year >= 2000 and date <= datetime.now(timezone.utc) + timedelta(minutes=5):
            return date
    raise ValueError('No usable email date')


def email_body(msg):
    body = msg.get_body(preferencelist=('plain',))
    if not body:
        return '[No plain-text body]'
    try:
        return body.get_content()[:20000]
    except (LookupError, UnicodeError):
        return '[Unable to decode body]'


def sync_mailbox(mailbox):
    account = mailbox['email'].lower()
    password = os.getenv(mailbox['password_env'], '')
    if not password:
        raise ValueError('Missing mailbox password environment variable')
    with imaplib.IMAP4_SSL(mailbox['host'], int(mailbox.get('port', 993)), ssl_context=ssl.create_default_context(), timeout=25) as client:
        client.login(account, password)
        # Read inbox first to establish Message-ID threading before sent replies.
        for folder, direction in [('INBOX', 'inbound'), (mailbox.get('sent_folder', 'Sent'), 'outbound')]:
            typ, _ = client.select('"' + folder.replace('"', '') + '"', readonly=True)
            if typ != 'OK':
                raise ValueError('Cannot open folder: ' + folder)
            validity = str(client.response('UIDVALIDITY')[1])
            with connect() as db:
                cursor = db.execute('SELECT * FROM cursors WHERE mailbox=? AND folder=?', (account, folder)).fetchone()
            last = cursor['uid'] if cursor and cursor['validity'] == validity else 0
            # First sync deliberately starts at the configured date to bound imports.
            since = datetime.strptime(mailbox.get('since', datetime.now().strftime('%Y-%m-%d')), '%Y-%m-%d').strftime('%d-%b-%Y')
            typ, found = client.uid('search', None, 'UID', str(last + 1) + ':*', 'SINCE', since)
            if typ != 'OK':
                raise ValueError('Mailbox search failed')
            for uid in sorted(int(u) for u in found[0].split() if int(u) > last):
                typ, raw = client.uid('fetch', str(uid), '(BODY.PEEK[])')
                if typ != 'OK':
                    raise ValueError('Mailbox fetch failed')
                data = next((x[1] for x in raw if isinstance(x, tuple)), None)
                if data is None:
                    raise ValueError('Empty mailbox response')
                msg = BytesParser(policy=policy.default).parsebytes(data)
                message_id = str(msg.get('Message-ID') or hashlib.sha256(data).hexdigest()).strip()
                refs = re.findall(r'<[^>]+>', str(msg.get('References', '')) + ' ' + str(msg.get('In-Reply-To', '')))
                with connect() as db:
                    thread = None
                    for ref in reversed(refs):
                        row = db.execute('SELECT conversation FROM mail_refs WHERE message_id=?', (ref,)).fetchone()
                        if row:
                            thread = row[0]
                            break
                    thread = thread or (refs[0] if refs else message_id)
                    db.execute('INSERT INTO mail_refs VALUES (?,?) ON CONFLICT DO NOTHING', (message_id, thread))
                addresses = getaddresses([str(msg.get('From' if direction == 'inbound' else 'To', ''))])
                customer = (addresses[0][1] if addresses else '') or 'Unknown'
                date = email_date(msg)
                automated = str(msg.get('Auto-Submitted', 'no')).lower() != 'no' or bool(msg.get('X-Autoreply'))
                ingest({'id': message_id + ':' + direction, 'channel': 'email', 'conversation': thread,
                        'customer': customer, 'direction': direction, 'timestamp': date.isoformat(),
                        'agent': mailbox.get('agent', account), 'automated': automated, 'mailbox': account,
                        'text': str(msg.get('Subject', '(No subject)')) + '\n' + email_body(msg)})
                with connect() as db:
                    db.execute('INSERT INTO cursors VALUES (?,?,?,?) ON CONFLICT (mailbox,folder) DO UPDATE SET validity=excluded.validity,uid=excluded.uid', (account, folder, validity, uid))
        HEALTH['email'][account] = {'status': 'Connected', 'last_sync': datetime.now(timezone.utc).isoformat()}


def deliver_alerts():
    if not os.getenv('SMTP_HOST') or not os.getenv('MANAGER_EMAIL'):
        return
    cfg = config()
    for q in snapshot()['queries']:
        if q['reply_at'] or q['minutes'] < cfg['escalation_minutes']:
            continue
        with connect() as db:
            if db.execute('SELECT 1 FROM alerts WHERE query_id=?', (q['id'],)).fetchone():
                continue
        msg = EmailMessage()
        msg['Subject'] = 'Riverwood: unanswered ' + q['channel'] + ' query'
        msg['From'] = os.environ['SMTP_FROM']
        msg['To'] = os.environ['MANAGER_EMAIL']
        msg.set_content(f"Customer: {q['customer']}\nAssigned CRM: {q['agent']}\nWaiting: {q['minutes']} business minutes\nOpen your Riverwood monitor to review.")
        with smtplib.SMTP(os.environ['SMTP_HOST'], int(os.getenv('SMTP_PORT', '587')), timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(os.environ['SMTP_USER'], os.environ['SMTP_PASSWORD'])
            smtp.send_message(msg)
        with connect() as db:
            db.execute('INSERT INTO alerts VALUES (?,?) ON CONFLICT (query_id) DO UPDATE SET delivered_at=excluded.delivered_at', (q['id'], datetime.now(timezone.utc).isoformat()))


def analysis_status():
    with connect() as db:
        row = db.execute('SELECT payload FROM analysis_state WHERE id=1').fetchone()
    result = json.loads(row[0]) if row else {'running': False, 'status': 'Not analyzed yet', 'mailboxes': [], 'finished_at': None}
    previous = result['mailboxes']
    result['mailboxes'] = [m for m in previous if m['email'].lower() != 'ai@riverwoodindia.com']
    if len(previous) != len(result['mailboxes']) and not result['running'] and result['mailboxes']:
        result['status'] = 'Complete' if all(m.get('success') for m in result['mailboxes']) else 'Complete with errors; some mailboxes could not be updated'
    return result


def save_analysis(value):
    with connect() as db:
        db.execute('INSERT INTO analysis_state VALUES (1,?) ON CONFLICT (id) DO UPDATE SET payload=excluded.payload', (json.dumps(value),))


def connection_dropped(exc):
    # IMAP4.abort is a lost connection; other IMAP4 errors, such as a wrong password, are final.
    return isinstance(exc, (OSError, imaplib.IMAP4.abort)) and not isinstance(exc, ssl.SSLCertVerificationError)


def sync_with_reconnect(mailbox, result, job):
    for attempt, wait in enumerate(RECONNECT_WAITS, 1):
        try:
            return sync_mailbox(mailbox)
        except Exception as exc:
            if not connection_dropped(exc):
                raise
        result['status'] = f'Connection dropped; reconnecting ({attempt} of {len(RECONNECT_WAITS)})…'
        save_analysis(job)
        time.sleep(wait)
    # Saved cursors make every attempt continue after the last imported email.
    return sync_mailbox(mailbox)


def analyze_mailboxes(job, mailboxes):
    try:
        for index, mailbox in enumerate(mailboxes):
            result = job['mailboxes'][index]
            result['status'] = 'Checking Inbox and Sent…'
            save_analysis(job)
            try:
                sync_with_reconnect(mailbox, result, job)
                result.update(status='Updated', success=True)
            except Exception as exc:
                if connection_dropped(exc):
                    reason = 'could not stay connected to the mail server (' + type(exc).__name__ + '); click Analyze emails to continue'
                else:
                    reason = 'mailbox login/access rejected' if isinstance(exc, imaplib.IMAP4.error) else type(exc).__name__
                result.update(status='Failed: ' + reason, success=False)
            save_analysis(job)
        if sheet.enabled():
            job['sheet'] = 'Updating…'
            save_analysis(job)
            try:
                sync_sheet()
                job['sheet'] = 'Updated'
            except Exception as exc:
                # Emails are already saved in the database; the next analysis retries the sheet.
                job['sheet'] = 'Failed: ' + type(exc).__name__ + '; will retry on next analysis'
        job['status'] = 'Complete' if all(r.get('success') for r in job['mailboxes']) else 'Complete with errors; some mailboxes could not be updated'
    except Exception:
        job['status'] = 'Analysis failed; click Analyze emails to retry'
    finally:
        job.update(running=False, finished_at=datetime.now(timezone.utc).isoformat())
        try:
            save_analysis(job)
        finally:
            ANALYSIS_LOCK.release()


def start_analysis():
    if not ANALYSIS_LOCK.acquire(blocking=False):
        return False
    try:
        mailboxes = config()['mailboxes']
        job = {'running': True, 'status': 'Analyzing emails', 'started_at': datetime.now(timezone.utc).isoformat(),
               'finished_at': None, 'mailboxes': [{'email': m['email'], 'status': 'Waiting'} for m in mailboxes]}
        save_analysis(job)
        threading.Thread(target=analyze_mailboxes, args=(job, mailboxes), daemon=True).start()
        return True
    except Exception:
        ANALYSIS_LOCK.release()
        raise


def seed_demo():
    now = datetime.now(timezone.utc)
    people = [('Aarav Sharma', 'whatsapp', 'Priya Mehta', 195, None), ('Neha Kapoor', 'email', 'Rahul Patil', 130, 24), ('Vikram Shah', 'whatsapp', 'Priya Mehta', 80, 12), ('Ananya Rao', 'email', 'Sneha Joshi', 75, None), ('Rohan Desai', 'whatsapp', 'Rahul Patil', 35, None), ('Meera Iyer', 'email', 'Sneha Joshi', 220, 48)]
    with LOCK, connect() as db:
        db.execute('DELETE FROM events WHERE demo=1')
    for i, (name, channel, agent, age, response) in enumerate(people):
        e = dict(id=str(i), channel=channel, conversation='demo-' + str(i), customer=name,
                 direction='inbound', timestamp=(now - timedelta(minutes=age)).isoformat(), agent=agent,
                 text=['Could you share the latest construction update?', 'I need help with my payment receipt.', 'When can we schedule a site visit?'][i % 3], project='Riverwood Estate')
        ingest(e, demo=True)
        if response is not None:
            ingest(dict(e, id=str(i) + '-reply', direction='outbound', text='Thank you for reaching out. I can help with that.', timestamp=(now - timedelta(minutes=age-response)).isoformat()), demo=True)


def validate_settings(value):
    cfg = config()
    for k in ('timezone', 'working_days', 'work_start', 'work_end', 'holidays', 'sla', 'escalation_minutes', 'agents'):
        if k in value:
            cfg[k] = value[k]
    ZoneInfo(cfg['timezone'])
    for k in ('work_start', 'work_end'):
        datetime.strptime(cfg[k], '%H:%M')
    if cfg['work_start'] >= cfg['work_end']:
        raise ValueError('Work end must be after work start')
    if not cfg['working_days'] or any(type(d) is not int or d not in range(7) for d in cfg['working_days']):
        raise ValueError('Select valid working days')
    for d in cfg['holidays']:
        datetime.strptime(d, '%Y-%m-%d')
    for v in [cfg['sla']['email'], cfg['sla']['whatsapp'], cfg['escalation_minutes']]:
        if type(v) not in (int, float) or not 1 <= v <= 10080:
            raise ValueError('Deadlines must be between 1 and 10080 minutes')
    if not isinstance(cfg['agents'], list) or any(not isinstance(x, str) or len(x) > 120 for x in cfg['agents']):
        raise ValueError('Invalid agents')
    return cfg


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Never log tokens, request bodies, query strings or customer information.
        pass

    def send(self, status, body, content='application/json'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', content)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        static = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
        if path in static:
            name, mime = static[path]
            return self.send(200, (ROOT / 'static' / name).read_bytes(), mime)
        if path == '/healthz':
            return self.send(200, {'status': 'ok'})
        if path == '/api/dashboard':
            return self.send(200, snapshot(demo='demo=1' in urlparse(self.path).query))
        if path == '/api/export':
            out = io.StringIO()
            writer = csv.writer(out)
            keys = ['customer', 'channel', 'agent', 'project', 'timestamp', 'reply_at', 'elapsed_seconds', 'minutes', 'status', 'breached']
            writer.writerow(keys)
            for q in snapshot(demo='demo=1' in urlparse(self.path).query)['queries']:
                values = [str(q[k] if q[k] is not None else '') for k in keys]
                writer.writerow(["'" + v if v.lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
            return self.send(200, out.getvalue(), 'text/csv; charset=utf-8')
        self.send(404, {'error': 'Not found'})

    def do_POST(self):
        if urlparse(self.path).path != '/api/analyze':
            return self.send(404, {'error': 'Not found'})
        # Analyze requires a JSON request; cross-origin browser forms cannot trigger it.
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            return self.send(415, {'error': 'JSON required'})
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 1024:
                return self.send(413, {'error': 'Invalid body size'})
            if not isinstance(json.loads(self.rfile.read(size)), dict):
                raise ValueError()
            started = start_analysis()
            return self.send(202 if started else 200, {'started': started, 'analysis': analysis_status()})
        except ValueError:
            self.send(400, {'error': 'Invalid JSON'})
        except Exception:
            self.send(500, {'error': 'Could not start analysis'})


if __name__ == '__main__':
    init_db()
    host, port = os.getenv('HOST', '127.0.0.1'), int(os.getenv('PORT', '8080'))
    print(f'Riverwood monitor: http://{host}:{port}', flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
