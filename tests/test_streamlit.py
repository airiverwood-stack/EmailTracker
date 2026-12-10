import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import app
from database import Connection

@unittest.skipUnless(importlib.util.find_spec('streamlit'), 'Install requirements.txt to test Streamlit')
class StreamlitTests(unittest.TestCase):
    def test_login_filters_actual_time_and_no_automatic_sync(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp:
            path=tmp+'/test.db'
            cfg=dict(app.DEFAULT,mailboxes=[{'email':'ai@example.test'}])
            with patch.dict(os.environ,{'ADMIN_TOKEN':'test-only-token','DATABASE_URL':'postgresql://test-placeholder'}), patch.object(app,'connect',side_effect=lambda:Connection(path)), patch.object(app,'config',return_value=cfg), patch.object(app,'sync_mailbox') as sync:
                app.init_db()
                base={'channel':'email','conversation':'one','customer':'customer@example.test','mailbox':'ai@example.test','agent':'Team','text':'Test subject'}
                app.ingest(dict(base,id='in',direction='inbound',timestamp='2026-01-05T03:52:03+00:00'))
                app.ingest(dict(base,id='out',direction='outbound',timestamp='2026-01-05T04:01:02+00:00'))
                app.ingest(dict(base,id='pending',conversation='two',direction='inbound',timestamp='2026-01-05T05:00:00+00:00'))
                at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'streamlit_app.py')).run(timeout=20)
                self.assertFalse(at.exception)
                self.assertEqual(len(at.dataframe),0)
                at.text_input[0].set_value('test-only-token')
                at.button[0].click().run(timeout=20)
                self.assertFalse(at.exception)
                table=at.dataframe[0].value
                self.assertIn('8 minutes 59 seconds',table['Actual reply time'].tolist())
                self.assertIn('—',table['Actual reply time'].tolist())
                self.assertIn('ai@example.test',table['Received by'].tolist())
                at.selectbox[0].select('Pending').run()
                self.assertEqual(len(at.dataframe[0].value),1)
                sync.assert_not_called()
                at.button(key='lock').click().run()
                self.assertEqual(len(at.dataframe),0)
                self.assertFalse(at.exception)
