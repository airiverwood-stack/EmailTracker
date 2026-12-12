import json
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
from datetime import datetime, timezone
import app

class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(app.os.environ, {'DATABASE_URL': '', 'MAILBOXES_JSON': ''})
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db, self.old_config = app.DB, app.CONFIG
        app.DB = self.tmp.name + '/test.sqlite3'
        app.CONFIG = Path(self.tmp.name) / 'config.json'
        cfg = dict(app.DEFAULT, working_days=list(range(7)), work_start='00:00', work_end='23:59', timezone='UTC')
        app.CONFIG.write_text(json.dumps(cfg))
        app.init_db()

    def tearDown(self):
        app.DB, app.CONFIG = self.old_db, self.old_config
        self.tmp.cleanup()
        self.env.stop()

    def event(self, id, minute, direction='inbound', **extra):
        return dict(id=id, channel='whatsapp', conversation='c1', customer='Customer', direction=direction,
                    timestamp=f'2026-01-05T10:{minute:02}:00+00:00', agent='CRM A', **extra)

    def test_followups_and_bot_do_not_reset_or_stop_timer(self):
        for e in [self.event('a',0),self.event('b',5),self.event('bot',7,'outbound',automated=True),self.event('human',20,'outbound')]:
            app.ingest(e)
        qs=app.snapshot()['queries']
        self.assertEqual(len(qs),1)
        self.assertEqual(qs[0]['minutes'],20)
        self.assertEqual(qs[0]['status'],'Replied')

    def test_disabled_ai_mailbox_is_hidden_without_deleting_history(self):
        app.ingest(dict(self.event('removed',0),mailbox='ai@riverwoodindia.com'))
        self.assertEqual(app.snapshot()['stats']['total'],0)
        app.ingest(dict(self.event('removed',0),mailbox='info@riverwoodindia.com'))
        self.assertEqual(app.snapshot()['queries'][0]['mailboxes'],['info@riverwoodindia.com'])

    def test_removed_mailbox_not_shown_in_saved_analysis(self):
        app.save_analysis({'running':False,'status':'Complete with errors','mailboxes':[
            {'email':'ai@riverwoodindia.com','success':False},
            {'email':'info@riverwoodindia.com','success':True}]})
        result=app.analysis_status()
        self.assertEqual(len(result['mailboxes']),1)
        self.assertEqual(result['status'],'Complete')

    def test_duplicates_and_new_response_cycle(self):
        self.assertTrue(app.ingest(self.event('a',0)))
        self.assertFalse(app.ingest(self.event('a',0)))
        app.ingest(self.event('r',10,'outbound'))
        app.ingest(self.event('b',20))
        self.assertEqual(len(app.snapshot()['queries']),2)

    def test_late_arrival_is_sorted(self):
        app.ingest(self.event('r',10,'outbound'))
        app.ingest(self.event('a',0))
        self.assertEqual(app.snapshot()['queries'][0]['minutes'],10)

    def test_weekends_and_holidays_excluded(self):
        cfg=dict(app.DEFAULT, holidays=['2026-01-12'])
        self.assertEqual(app.minutes('2026-01-10T17:50:00+05:30','2026-01-13T09:10:00+05:30',cfg),20)

    def test_demo_is_isolated(self):
        app.ingest(self.event('a',0), demo=True)
        self.assertEqual(app.snapshot()['stats']['total'],0)
        self.assertEqual(app.snapshot(True)['stats']['total'],1)

    def test_same_id_on_different_channels(self):
        e=self.event('a',0)
        app.ingest(e)
        app.ingest(dict(e,channel='email'))
        self.assertEqual(app.snapshot()['stats']['total'],2)

    def test_bad_events_rejected(self):
        for patch in [dict(timestamp='2026-01-01T00:00:00'),dict(automated='false'),dict(direction='delivered')]:
            with self.assertRaises(ValueError):app.ingest(dict(self.event('a',0),**patch))

    def test_settings_validation(self):
        with self.assertRaises(ValueError):app.validate_settings({'work_end':'08:00','work_start':'09:00'})
        with self.assertRaises(ValueError):app.validate_settings({'sla':{'email':0,'whatsapp':30}})

    def test_smtp_escalation_is_deduplicated(self):
        app.ingest(self.event('a',0))
        env={'SMTP_HOST':'smtp.example.test','SMTP_USER':'test','SMTP_PASSWORD':'test',
             'SMTP_FROM':'tracker@example.test','MANAGER_EMAIL':'manager@example.test'}
        with patch.dict(app.os.environ,env), patch.object(app.smtplib,'SMTP') as smtp:
            app.deliver_alerts()
            app.deliver_alerts()
            self.assertEqual(smtp.return_value.__enter__.return_value.send_message.call_count,1)

    def test_imap_inbox_and_sent_thread_matching(self):
        incoming=b'From: Customer <customer@example.test>\r\nTo: info@example.test\r\nMessage-ID: <in-1>\r\nDate: Mon, 5 Jan 2026 10:00:00 +0000\r\nSubject: Help\r\n\r\nNeed an update'
        reply=b'From: info@example.test\r\nTo: customer@example.test\r\nMessage-ID: <out-1>\r\nIn-Reply-To: <in-1>\r\nDate: Mon, 5 Jan 2026 10:20:00 +0000\r\nSubject: Re: Help\r\n\r\nHere is your update'
        client=MagicMock()
        folder=['INBOX']
        def select(name,readonly):
            folder[0]=name.strip('"')
            self.assertTrue(readonly)
            return 'OK',[]
        def uid(command,*args):
            if command=='search':return 'OK',[b'1']
            return 'OK',[(b'1',incoming if folder[0]=='INBOX' else reply)]
        client.select.side_effect=select
        client.uid.side_effect=uid
        client.response.return_value=('UIDVALIDITY',[b'1'])
        with patch.dict(app.os.environ,{'TEST_MAIL_PASSWORD':'test'}), patch.object(app.imaplib,'IMAP4_SSL') as imap:
            imap.return_value.__enter__.return_value=client
            app.sync_mailbox({'email':'info@example.test','host':'mail.example.test','password_env':'TEST_MAIL_PASSWORD','agent':'CRM','since':'2026-01-01'})
        q=app.snapshot()['queries']
        self.assertEqual(len(q),1)
        self.assertEqual(q[0]['minutes'],20)
        self.assertEqual(q[0]['status'],'Replied')

    def test_actual_time_outside_business_hours(self):
        cfg=app.config()
        cfg.update(work_start='09:00',work_end='18:00')
        app.CONFIG.write_text(json.dumps(cfg))
        app.ingest(dict(self.event('in',0),timestamp='2026-01-05T03:52:03+00:00'))
        app.ingest(dict(self.event('out',0,'outbound'),timestamp='2026-01-05T04:01:02+00:00'))
        q=app.snapshot()['queries'][0]
        self.assertEqual(q['elapsed_seconds'],539)
        self.assertEqual(q['minutes'],0)
        self.assertEqual(q['status'],'Replied')

    def test_receiving_mailboxes_preserved_on_duplicates(self):
        event=self.event('a',0)
        app.ingest(dict(event,mailbox='ai@example.test'))
        app.ingest(dict(event,mailbox='info@example.test'))
        q=app.snapshot()['queries'][0]
        self.assertEqual(q['mailboxes'],['ai@example.test','info@example.test'])
        self.assertEqual(app.snapshot()['stats']['total'],1)

    def test_analysis_continues_after_mailbox_failure(self):
        boxes=[{'email':'one@example.test'},{'email':'two@example.test'}]
        job={'running':True,'mailboxes':[{'email':m['email'],'status':'Waiting'} for m in boxes]}
        app.ANALYSIS_LOCK.acquire()
        with patch.object(app,'sync_mailbox',side_effect=[app.imaplib.IMAP4.error('private details'),None]) as sync:
            app.analyze_mailboxes(job,boxes)
        result=app.analysis_status()
        self.assertFalse(result['running'])
        self.assertEqual(sync.call_count,2)
        self.assertFalse(result['mailboxes'][0]['success'])
        self.assertTrue(result['mailboxes'][1]['success'])
        self.assertNotIn('private details',json.dumps(result))
        self.assertIsNotNone(result['finished_at'])

    def test_duplicate_analysis_does_not_start_worker(self):
        app.ANALYSIS_LOCK.acquire()
        try:
            with patch.object(app.threading,'Thread') as thread:
                self.assertFalse(app.start_analysis())
                thread.assert_not_called()
        finally:app.ANALYSIS_LOCK.release()

    def test_restart_marks_interrupted_analysis_without_sync(self):
        app.save_analysis({'running':True,'status':'Analyzing','mailboxes':[]})
        with patch.object(app,'sync_mailbox') as sync:
            app.init_db()
            self.assertFalse(app.analysis_status()['running'])
            self.assertIn('Interrupted',app.analysis_status()['status'])
            app.snapshot()
            sync.assert_not_called()

if __name__=='__main__':unittest.main()
