"""Separate HTTPS-hosted WSGI receiver sharing DATABASE_URL with Streamlit.
Run: gunicorn webhook_receiver:application --bind 0.0.0.0:8000
"""
import hmac
import json
import os
import threading
import app

_initialized = False
_init_lock = threading.Lock()


def application(environ, start_response):
    def respond(code, value):
        body = json.dumps(value).encode()
        start_response(code, [('Content-Type', 'application/json'), ('Content-Length', str(len(body)))])
        return [body]
    if environ.get('PATH_INFO') != '/api/webhooks/aisensy':
        return respond('404 Not Found', {'error': 'Not found'})
    if environ.get('REQUEST_METHOD') != 'POST':
        return respond('405 Method Not Allowed', {'error': 'POST required'})
    token = os.getenv('WEBHOOK_TOKEN', '')
    if not token or not hmac.compare_digest(environ.get('HTTP_AUTHORIZATION', ''), 'Bearer ' + token):
        return respond('401 Unauthorized', {'error': 'Unauthorized'})
    if not os.getenv('DATABASE_URL'):
        return respond('503 Service Unavailable', {'error': 'Persistent database not configured'})
    try:
        size = int(environ.get('CONTENT_LENGTH', '0'))
        if not 0 < size <= 1024 * 1024:
            return respond('413 Payload Too Large', {'error': 'Invalid body size'})
        payload = json.loads(environ['wsgi.input'].read(size))
        if not isinstance(payload, dict):
            raise ValueError('Expected a JSON object')
        event = app.mapped_event(payload)
        global _initialized
        with _init_lock:
            if not _initialized:
                app.init_db(reset_interrupted=False)
                _initialized = True
        saved = app.ingest(event)
        return respond('200 OK', {'saved': saved})
    except (ValueError, KeyError, TypeError):
        return respond('400 Bad Request', {'error': 'Invalid message event or missing mapping'})
    except Exception:
        return respond('503 Service Unavailable', {'error': 'Unable to save event; retry delivery'})
