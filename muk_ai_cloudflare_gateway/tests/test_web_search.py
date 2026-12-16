from unittest.mock import Mock, patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from ..providers.web_search import CloudflareCeramicBackend, CloudflareExaBackend
from odoo.addons.muk_ai.tools.web_search import SearchQuery, search_backend

SESSION = 'odoo.addons.muk_ai.tools.web_search.http_session'


@tagged('post_install', '-at_install')
class TestCloudflareWebSearch(TransactionCase):
    def _configure(self, backend, url):
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('muk_ai.search_backend', backend)
        params.set_param('muk_ai.search_api_key', 'search-token')
        params.set_param('muk_ai.search_url', url)
        return search_backend(self.env)

    def test_each_provider_is_a_backend_in_the_settings(self):
        offered = dict(self.env['res.config.settings']._selection_ai_search_backend())
        self.assertEqual(
            offered['cloudflare_ceramic'], 'Cloudflare Web Search (Ceramic)'
        )
        self.assertIn('cloudflare_exa', offered)
        self.assertIn('cloudflare_linkup', offered)

    def test_the_request_goes_to_the_account_through_its_gateway(self):
        backend = self._configure('cloudflare_exa', 'acct123/parts-gateway')

        request = backend.build_request(
            SearchQuery('4955831CUM oil cooler', count=25, site='kenworth.com')
        )

        self.assertIsInstance(backend, CloudflareExaBackend)
        self.assertEqual(
            request['url'],
            'https://api.cloudflare.com/client/v4/accounts/acct123/ai/websearch/',
        )
        self.assertEqual(request['headers'], {'Authorization': 'Bearer search-token'})
        self.assertEqual(
            request['json'],
            {
                'query': '4955831CUM oil cooler site:kenworth.com',
                'provider': 'exa',
                'limit': 10,
                'options': {'gateway': {'id': 'parts-gateway'}},
            },
        )

    def test_without_a_gateway_the_default_one_is_used(self):
        backend = self._configure('cloudflare_ceramic', 'acct123')

        request = backend.build_request(SearchQuery('seal o ring', count=3))

        self.assertEqual(request['json']['provider'], 'ceramic')
        self.assertEqual(request['json']['limit'], 3)
        self.assertEqual(request['json']['options'], {'gateway': {'id': 'default'}})

    def test_a_url_is_refused_so_the_token_stays_with_cloudflare(self):
        backend = self._configure('cloudflare_ceramic', 'http://searxng:8080')

        with self.assertRaises(UserError):
            backend.build_request(SearchQuery('seal'))

    def test_results_become_hits(self):
        backend = CloudflareCeramicBackend(api_key='search-token', url='acct123')
        body = {
            'items': [
                {
                    'url': 'https://parts.example/4955831',
                    'title': 'Oil cooler kit 4955831',
                    'description': 'Cummins oil cooler kit for ISX engines.',
                    'favicon': 'https://parts.example/favicon.ico',
                },
                {'title': 'no url'},
            ],
            'metadata': {'query': '4955831', 'latencyMs': 612},
        }
        response = Mock(json=Mock(return_value=body), raise_for_status=Mock())

        with patch(SESSION) as session:
            session.return_value.request.return_value = response
            hits = backend.search(SearchQuery('4955831'))

        self.assertEqual(len(hits), 1)
        self.assertEqual(
            (hits[0].url, hits[0].title, hits[0].snippet, hits[0].icon),
            (
                'https://parts.example/4955831',
                'Oil cooler kit 4955831',
                'Cummins oil cooler kit for ISX engines.',
                'https://parts.example/favicon.ico',
            ),
        )

    def test_results_in_cloudflares_envelope_are_read_too(self):
        backend = CloudflareCeramicBackend(api_key='search-token', url='acct123')

        hits = backend.parse(
            {'success': True, 'result': {'items': [{'url': 'https://a.example'}]}}
        )

        self.assertEqual([hit.url for hit in hits], ['https://a.example'])
