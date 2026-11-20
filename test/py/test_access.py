"""Request access rules: these guard an endpoint that runs any Python it's sent."""

import unittest

import support  # noqa: F401  (puts scripts/ on sys.path)
import acromcp_core as core

TOKEN = 'secret-token'


def request(**overrides):
    req = {
        'method': 'GET',
        'uri': '/',
        'clientAddress': '127.0.0.1:50000',
        'Host': 'localhost:54200',
        'Authorization': 'Bearer ' + TOKEN,
    }
    req.update(overrides)
    return {k: v for k, v in req.items() if v is not None}


class TestHelpers(unittest.TestCase):

    def test_header_lookup_ignores_case(self):
        self.assertEqual(core.header({'content-TYPE': 'application/json'}, 'Content-Type'), 'application/json')
        self.assertEqual(core.header({}, 'Origin'), '')

    def test_host_part(self):
        self.assertEqual(core.host_part('localhost:54200'), 'localhost')
        self.assertEqual(core.host_part('[::1]:54200'), '::1')
        self.assertEqual(core.host_part('::1'), '::1')
        self.assertEqual(core.host_part(' 127.0.0.1 '), '127.0.0.1')
        self.assertEqual(core.host_part(None), '')

    def test_loopback_client(self):
        for address in ('127.0.0.1:1', '127.5.5.5:1', '[::1]:1', '::1', '::ffff:127.0.0.1'):
            self.assertTrue(core.is_loopback_client(address), address)
        for address in ('192.168.1.10:1', '10.0.0.1', '', 'localhost:1', 'not-an-ip'):
            self.assertFalse(core.is_loopback_client(address), address)

    def test_loopback_host(self):
        for host in ('localhost', 'LOCALHOST:54200', '127.0.0.1:54200', '[::1]:54200'):
            self.assertTrue(core.is_loopback_host(host), host)
        for host in ('evil.example.com', 'localhost.evil.com', '192.168.1.10:54200', ''):
            self.assertFalse(core.is_loopback_host(host), host)


class TestCheckAccess(unittest.TestCase):

    def test_allows_a_local_request_with_the_token(self):
        self.assertIsNone(core.check_access(request(), TOKEN))

    def test_rejects_other_machines(self):
        self.assertEqual(core.check_access(request(clientAddress='192.168.1.20:5000'), TOKEN)[0], 403)

    def test_rejects_a_foreign_host_header(self):
        # DNS rebinding: a page on evil.example.com resolved to 127.0.0.1
        self.assertEqual(core.check_access(request(Host='evil.example.com:54200'), TOKEN)[0], 403)

    def test_rejects_browser_requests(self):
        self.assertEqual(core.check_access(request(Origin='https://example.com'), TOKEN)[0], 403)
        self.assertEqual(core.check_access(request(origin='null'), TOKEN)[0], 403)

    def test_requires_the_token(self):
        self.assertEqual(core.check_access(request(Authorization=None), TOKEN)[0], 401)
        self.assertEqual(core.check_access(request(Authorization='Bearer wrong'), TOKEN)[0], 401)
        self.assertEqual(core.check_access(request(Authorization='Basic ' + TOKEN), TOKEN)[0], 401)

    def test_token_scheme_and_spacing(self):
        self.assertIsNone(core.check_access(request(Authorization='bearer ' + TOKEN), TOKEN))
        self.assertIsNone(core.check_access(request(Authorization='Bearer  ' + TOKEN + ' '), TOKEN))

    def test_rejects_everything_before_a_token_exists(self):
        self.assertEqual(core.check_access(request(), None)[0], 401)
        self.assertEqual(core.check_access(request(Authorization='Bearer '), '')[0], 401)

    def test_post_needs_a_json_body(self):
        post = dict(method='POST')
        self.assertEqual(core.check_access(request(**post), TOKEN)[0], 415)
        self.assertEqual(core.check_access(request(**post, **{'Content-Type': 'text/plain'}), TOKEN)[0], 415)
        self.assertIsNone(core.check_access(request(**post, **{'Content-Type': 'application/json'}), TOKEN))
        self.assertIsNone(core.check_access(
            request(**post, **{'Content-Type': 'application/json; charset=utf-8'}), TOKEN))

    def test_address_check_comes_before_the_token(self):
        # A remote caller learns nothing about the token
        status, _ = core.check_access(request(clientAddress='10.0.0.5:1', Authorization=None), TOKEN)
        self.assertEqual(status, 403)


if __name__ == '__main__':
    unittest.main()
