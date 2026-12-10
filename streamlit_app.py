"""Streamlit entry point. Deploy this file, not app.py."""
import hmac
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st

st.set_page_config(page_title='Riverwood Email Tracker', page_icon='✉', layout='wide')
# Streamlit secrets are copied only into process memory, never into repository files.
try:
    for name in ('DATABASE_URL', 'ADMIN_TOKEN', 'MAILBOXES_JSON', 'MAILBOX_AI_PASSWORD',
                 'MAILBOX_INFO_PASSWORD', 'MAILBOX_PRITI_PASSWORD', 'MAILBOX_SANTOSH_PASSWORD'):
        if name in st.secrets:
            os.environ[name] = str(st.secrets[name])
except FileNotFoundError:
    pass

import app

st.title('Riverwood · Email Tracker')
if not os.getenv('ADMIN_TOKEN'):
    st.error('Set ADMIN_TOKEN in Streamlit Secrets before using this app.')
    st.stop()

if not st.session_state.get('authenticated'):
    with st.form('login'):
        entered = st.text_input('Access token', type='password')
        submitted = st.form_submit_button('Open tracker')
    if submitted:
        if hmac.compare_digest(entered, os.environ['ADMIN_TOKEN']):
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error('Invalid access token.')
    st.stop()

if st.button('Lock', key='lock'):
    st.session_state.clear()
    st.rerun()

if not os.getenv('DATABASE_URL'):
    st.error('Add DATABASE_URL to Streamlit Secrets. Use a PostgreSQL connection URL with SSL enabled; cloud data must not rely on local files.')
    st.stop()

@st.cache_resource
def initialize_database():
    app.init_db()
    return True

try:
    initialize_database()
except Exception:
    st.error('Could not connect to PostgreSQL. Check DATABASE_URL and database availability.')
    st.stop()


def duration(seconds):
    seconds = max(0, round(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    for value, unit in ((hours, 'hour'), (minutes, 'minute'), (seconds, 'second')):
        if value or (unit == 'second' and not parts):
            parts.append(f"{value} {unit}{'' if value == 1 else 's'}")
    return ' '.join(parts)


def display_time(value):
    if not value:
        return '—'
    return datetime.fromisoformat(value).astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y, %I:%M:%S %p IST')


try:
    polling = app.analysis_status().get('running', False)
except Exception:
    st.error('Unable to read analysis status. Check database availability and reload.')
    st.stop()


@st.fragment(run_every='2s' if polling else None)
def tracker():
    try:
        data = app.snapshot()
    except Exception:
        st.error('Unable to load saved email records. Please retry when the database is available.')
        return
    job = data['analysis']
    running = job['running']
    st.caption(' · '.join(data['mailboxes']) or 'No mailboxes configured')
    if st.button('Analyze emails', type='primary', disabled=running or not data['mailboxes']):
        try:
            app.start_analysis()
            st.rerun()
        except Exception:
            st.error('Could not start analysis. Check database availability and mailbox settings.')
    if running:
        st.info('Analyzing Inbox and Sent folders… You can leave this page open to see progress.')
        st.session_state.was_analyzing = True
    elif st.session_state.pop('was_analyzing', False):
        st.rerun()  # Stop progress polling once the job has finished.
    if job.get('finished_at'):
        st.caption('Last analysis: ' + display_time(job['finished_at']))
    st.caption(job['status'])
    for result in job['mailboxes']:
        if result.get('success') is False:
            st.warning(result['email'] + ': ' + result['status'])
        else:
            st.caption(result['email'] + ': ' + result['status'])

    queries = [q for q in data['queries'] if q['channel'] == 'email']
    one, two, three = st.columns(3)
    one.metric('Received', len(queries))
    two.metric('Pending', sum(not q['reply_at'] for q in queries))
    three.metric('Replied', sum(bool(q['reply_at']) for q in queries))
    left, middle, right = st.columns([2, 1, 1])
    search = left.text_input('Search sender or subject').strip().lower()
    status = middle.selectbox('Status', ['All emails', 'Pending', 'Replied'])
    mailbox = right.selectbox('Received by', ['All mailboxes'] + data['mailboxes'])
    filtered = [q for q in queries
                if (status == 'All emails' or bool(q['reply_at']) == (status == 'Replied'))
                and (mailbox == 'All mailboxes' or mailbox in q['mailboxes'])
                and search in (q['customer'] + ' ' + q['text'].split('\n')[0]).lower()]
    rows = [{'From': q['customer'], 'Subject': q['text'].split('\n')[0],
             'Received by': ', '.join(q['mailboxes']), 'Received': display_time(q['timestamp']),
             'Replied': display_time(q['reply_at']),
             'Actual reply time': duration(q['elapsed_seconds']) if q['reply_at'] else '—',
             'Status': 'Replied' if q['reply_at'] else 'Pending'} for q in filtered]
    if rows:
        st.dataframe(rows, hide_index=True, width='stretch')
        chosen = st.selectbox('View conversation', range(len(filtered)),
                              format_func=lambda i: filtered[i]['customer'] + ' · ' + filtered[i]['text'].split('\n')[0] + ' · ' + display_time(filtered[i]['timestamp']), index=None)
        if chosen is not None:
            for event in filtered[chosen]['history']:
                with st.expander(('Received' if event['direction'] == 'inbound' else 'Sent') + ' · ' + display_time(event['timestamp'])):
                    st.text(event['text'])
    else:
        st.info('No emails match these filters.' if queries else 'Click Analyze emails to import your mailbox history.')
    st.caption('Emails are checked only when you click Analyze. Reply times use the original timestamps.')

tracker()
