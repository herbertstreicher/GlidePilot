import unittest
from safari_playback import verified_url,TEST_QUERY,search_url

class SafariURL(unittest.TestCase):
    def read(self,*items,doc=None):
        return verified_url(dict(AXChildren=items,AXDocument=doc),lambda el,k:el.get(k))
    def test_no_document(self):
        url=search_url(TEST_QUERY)
        self.assertEqual(self.read(dict(AXRole='AXWebArea',AXURL=url)),url)
    def test_safari_address(self):
        url=search_url(TEST_QUERY)
        self.assertEqual(self.read(dict(AXRole='AXTextField',AXIdentifier='WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD',AXValue=url.replace('+','%20'))),url)
    def test_mismatched(self):
        self.assertIsNone(self.read(dict(AXRole='AXWebArea',AXURL=search_url(TEST_QUERY)),doc='https://example.org/'))
    def test_untrusted_child(self):
        inner=dict(AXRole='AXWebArea',AXURL=search_url(TEST_QUERY))
        self.assertIsNone(self.read(dict(AXRole='AXWebArea',AXChildren=[inner])))
    def test_other_query(self):
        self.assertIsNone(self.read(doc=search_url('unrelated')))
