import unittest
import hashlib
from unittest.mock import patch
from email_categories import classify_sender, STAFF, CUSTOMERS


class CategoryTests(unittest.TestCase):
    def test_imported_lists(self):
        self.assertEqual(len(STAFF), 18)
        self.assertEqual(len(CUSTOMERS), 255)
        self.assertFalse(STAFF & CUSTOMERS)

    def test_normalization_and_domain_matching(self):
        self.assertEqual(classify_sender(' Person < NEW@RIVERWOODINDIA.COM > '), 'Staff')
        address = 'customer@example.test'
        digest = hashlib.sha256(address.encode()).hexdigest()
        with patch('email_categories.CUSTOMERS', {digest}):
            self.assertEqual(classify_sender('  ' + address.upper() + '  '), 'Existing customers')
            with patch('email_categories.STAFF', {digest}):
                self.assertEqual(classify_sender(address), 'Staff')
        self.assertEqual(classify_sender('new@example.test'), 'Potential customers')
        self.assertEqual(classify_sender('new@riverwoodindia.com.example.test'), 'Potential customers')
