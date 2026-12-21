import json

from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestMcpController(HttpCase):

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _mcp_request(self, data, headers=None):
        all_headers = {
            'Content-Type': 'application/json',
        }
        if headers:
            all_headers.update(headers)
        return self.url_open(
            '/mcp',
            data=json.dumps(data),
            headers=all_headers,
        )

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_mcp_post_without_auth_is_rejected(self):
        response = self._mcp_request({
            'jsonrpc': '2.0',
            'id': 1,
            'method': 'initialize',
            'params': {},
        })
        self.assertEqual(response.status_code, 401)
        self.assertRegex(response.headers['WWW-Authenticate'], '(?i)^bearer')

    def test_rejected_keys_are_logged_by_their_prefix_only(self):
        logger = 'odoo.addons.muk_mcp.models.ir_http'
        request = {'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}
        with self.assertNoLogs(logger, 'INFO'):
            self._mcp_request(request)
        with self.assertLogs(logger, 'INFO') as logs:
            response = self._mcp_request(
                request,
                headers={'Authorization': 'Bearer this-token-does-not-exist'},
            )
        self.assertEqual(response.status_code, 401)
        self.assertIn('key this-tok from 127.0.0.1', logs.output[0])
        self.assertNotIn('does-not-exist', logs.output[0])

    def test_mcp_get_without_auth_is_rejected(self):
        response = self.url_open('/mcp', headers={
            'Accept': 'text/event-stream',
        })
        self.assertNotEqual(response.status_code, 200)
