import io
import json
import os
import unittest
from unittest.mock import patch
import aisensy
import webhook_receiver

class AiSensyTests(unittest.TestCase):
    def setUp(self):
        self.fields={k:k for k in aisensy.REQUIRED}
        self.event=dict(id='one',conversation='customer',customer='+919999999999',direction='inbound',timestamp='2026-01-01T10:00:00+00:00',agent='CRM',automated=False)

    def test_mapping_and_explicit_enum_transforms(self):
        fields=dict(self.fields,direction={'path':'direction','values':{'received':'inbound'}})
        result=aisensy.normalize(dict(self.event,direction='received'),fields)
        self.assertEqual(result['direction'],'inbound')
        self.assertEqual(result['channel'],'whatsapp')

    def test_delivery_updates_and_unknown_automation_rejected(self):
        for event in [dict(self.event,direction='delivered'),dict(self.event,automated='false'),dict(self.event,direction='outbound',agent='')]:
            with self.assertRaises(ValueError):aisensy.normalize(event,self.fields)

    def test_key_alone_is_not_connection(self):
        with patch.dict(os.environ,{'AISENSY_API_KEY':'test','AISENSY_MAPPING_JSON':''}):
            result=aisensy.connection_status({},[])
            self.assertTrue(result['api_key_saved'])
            self.assertEqual(result['status'],'Awaiting event setup')
            self.assertNotIn('test',json.dumps(result))

    def test_receiver_authentication_and_event_persistence(self):
        body=json.dumps(self.event).encode()
        env={'PATH_INFO':'/api/webhooks/aisensy','REQUEST_METHOD':'POST','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body)}
        codes=[]
        with patch.dict(os.environ,{'WEBHOOK_TOKEN':'test-hook','DATABASE_URL':'test-db'}),patch.object(webhook_receiver.app,'ingest',return_value=True) as ingest,patch.object(webhook_receiver.app,'mapped_event',return_value=self.event),patch.object(webhook_receiver.app,'init_db'):
            webhook_receiver.application(env,lambda code,headers:codes.append(code))
            self.assertEqual(codes[-1],'401 Unauthorized');ingest.assert_not_called()
            env['HTTP_AUTHORIZATION']='Bearer test-hook'
            webhook_receiver.application(env,lambda code,headers:codes.append(code))
            self.assertEqual(codes[-1],'200 OK');ingest.assert_called_once()
