"""Explicit, account-specific webhook mapping; no guessed AiSensy API calls."""
import json
import os

REQUIRED = {'id', 'conversation', 'customer', 'direction', 'timestamp', 'agent', 'automated'}


def mapping(config):
    raw = os.getenv('AISENSY_MAPPING_JSON', '')
    return json.loads(raw) if raw else config.get('aisensy_fields', {})


def normalize(payload, fields):
    if not fields or not REQUIRED.issubset(fields):
        raise ValueError('Awaiting AiSensy incoming and human-reply event mapping')
    result = {'channel': 'whatsapp'}
    try:
        for field, spec in fields.items():
            if field not in REQUIRED | {'text', 'project'}:
                raise ValueError('Unsupported mapped field')
            if isinstance(spec, str):
                spec = {'path': spec}
            # Constants are allowed only when documented for the selected event stream.
            if 'value' in spec:
                value = spec['value']
            else:
                value = payload
                for segment in spec['path'].split('.'):
                    value = value[int(segment)] if isinstance(value, list) else value[segment]
            if 'values' in spec:
                value = spec['values'][str(value)]
            result[field] = value
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ValueError('Webhook does not match the configured event mapping') from None
    if result['direction'] not in ('inbound', 'outbound'):
        raise ValueError('Only message events with inbound/outbound direction are accepted')
    if not isinstance(result['automated'], bool):
        raise ValueError('Explicit boolean human/automated classification is required')
    if result['direction'] == 'outbound' and not result['automated'] and not result['agent']:
        raise ValueError('Human reply is missing its agent identity')
    return result


def connection_status(config, events):
    whatsapp = [e for e in events if e['channel'] == 'whatsapp' and not e['demo']]
    fields = mapping(config)
    incoming = sum(e['direction'] == 'inbound' for e in whatsapp)
    human = sum(e['direction'] == 'outbound' and not e['automated'] for e in whatsapp)
    ready = REQUIRED.issubset(fields)
    return {'api_key_saved': bool(os.getenv('AISENSY_API_KEY')),
            'mapping_configured': ready, 'incoming_events': incoming, 'human_reply_events': human,
            'last_event_at': max((e['timestamp'] for e in whatsapp), default=None),
            'status': 'Incoming and human reply events received' if incoming and human else
                      'Awaiting incoming and human reply events' if ready else 'Awaiting event setup'}
