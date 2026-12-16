"""Cloudflare's Web Search API as a MuK AI web search backend.

https://developers.cloudflare.com/web-search/ (open beta since 2026-10-02). One
backend per search provider Cloudflare offers, so the choice is the settings'
**Web Search Backend** and nothing else; each search is billed to the account's
AI Gateway credits at that provider's list price.
"""

from __future__ import annotations

import re

from odoo.exceptions import UserError
from odoo.tools.translate import LazyTranslate

from .cloudflare import CLOUDFLARE_API_BASE
from odoo.addons.muk_ai.tools.web_search import (
    SEARCH_BACKENDS,
    SearchBackend,
    SearchHit,
    SearchQuery,
)

_lt = LazyTranslate('muk_ai_cloudflare_gateway')

# The API's own limit on the results of one search.
MAX_RESULTS = 10
DEFAULT_GATEWAY = 'default'
# What the URL setting holds for this backend: "<account id>" or
# "<account id>/<gateway id>". Cloudflare names are plain, so anything else is a
# typo, or a URL left over from another backend.
_ACCOUNT_GATEWAY = re.compile(r'^([0-9A-Za-z]+)(?:/([0-9A-Za-z_-]+))?$')


class CloudflareSearchBackend(SearchBackend):
    """Cloudflare Web Search, a POST to the account's ``ai/websearch`` endpoint.

    It is authenticated with a Cloudflare API token holding *Workers AI Read*
    and *AI Gateway Read*.

    MuK AI's settings give a backend an API key and a URL. Here the key is that
    token and the URL setting holds the account id, optionally followed by
    ``/<gateway id>``; the request always goes to ``api.cloudflare.com``, so the
    token cannot be sent anywhere else.
    """

    provider = ''
    needs_url = True

    def _account_and_gateway(self) -> tuple[str, str]:
        """Read the account id and the gateway id from the URL setting.

        :raise UserError: when the setting is not ``<account>[/<gateway>]``
        """
        match = _ACCOUNT_GATEWAY.match(self.url.strip())
        if not match:
            raise UserError(
                _lt(
                    'Web search backend %s takes your Cloudflare account id as '
                    'its URL, optionally followed by /<gateway id>.',
                    self.label,
                )
            )
        return match[1], match[2] or DEFAULT_GATEWAY

    def build_request(self, query: SearchQuery) -> dict:
        """Map the query to the Web Search API's body.

        The API filters neither by site nor by date: a site goes into the query
        as the ``site:`` operator, and freshness is left out.
        """
        account, gateway = self._account_and_gateway()
        return {
            'method': 'POST',
            'url': f'{CLOUDFLARE_API_BASE}/accounts/{account}/ai/websearch/',
            'json': {
                'query': query.scoped_query,
                'provider': self.provider,
                'limit': max(1, min(query.count, MAX_RESULTS)),
                'options': {'gateway': {'id': gateway}},
            },
            'headers': {'Authorization': f'Bearer {self.api_key}'},
        }

    def parse(self, payload: dict) -> list[SearchHit]:
        """Read ``items[]`` from the body or from Cloudflare's ``result`` envelope."""
        if 'items' not in payload and isinstance(payload.get('result'), dict):
            payload = payload['result']
        return [
            SearchHit(
                url=entry.get('url') or '',
                title=entry.get('title') or '',
                snippet=entry.get('description') or '',
                published=entry.get('lastModified') or None,
                icon=entry.get('favicon') or None,
            )
            for entry in payload.get('items') or []
            if isinstance(entry, dict) and entry.get('url')
        ]


class CloudflareCeramicBackend(CloudflareSearchBackend):
    """Ceramic.ai, Cloudflare's default: the cheapest, with long descriptions."""

    code = 'cloudflare_ceramic'
    label = 'Cloudflare Web Search (Ceramic)'
    provider = 'ceramic'


class CloudflareExaBackend(CloudflareSearchBackend):
    """Exa, in its ``auto`` search type."""

    code = 'cloudflare_exa'
    label = 'Cloudflare Web Search (Exa)'
    provider = 'exa'


class CloudflareLinkupBackend(CloudflareSearchBackend):
    """Linkup, at ``fast`` depth with raw results."""

    code = 'cloudflare_linkup'
    label = 'Cloudflare Web Search (Linkup)'
    provider = 'linkup'


for _backend in (
    CloudflareCeramicBackend,
    CloudflareExaBackend,
    CloudflareLinkupBackend,
):
    SEARCH_BACKENDS[_backend.code] = _backend
