"""Sender classification from the supplied customer and staff workbook."""
import hashlib
import json
from email.utils import parseaddr
from pathlib import Path

CATEGORIES = ('Staff', 'Existing customers', 'Potential customers')
_contacts = json.loads(Path(__file__).with_name('email_categories.json').read_text())
STAFF = frozenset(_contacts['staff'])
CUSTOMERS = frozenset(_contacts['existing_customers'])


def classify_sender(sender):
    address = parseaddr(str(sender).strip())[1].strip().lower()
    fingerprint = hashlib.sha256(address.encode()).hexdigest()
    if address.rpartition('@')[2] == 'riverwoodindia.com' or fingerprint in STAFF:
        return 'Staff'
    if fingerprint in CUSTOMERS:
        return 'Existing customers'
    return 'Potential customers'
