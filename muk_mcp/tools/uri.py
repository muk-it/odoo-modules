from __future__ import annotations

import re
from hashlib import sha1
from typing import Any
from urllib.parse import urlparse

EMBEDDED_FILE = re.compile(r'data:[\w.+/-]+(?:;[\w.+=-]+)*;base64,[A-Za-z0-9+/=]+')
EMBEDDED_REFERENCE = re.compile(
    r'odoo://record/([\w.]+)/(\d+)/(\w+)#([0-9a-f]{12})',
)


def attachment_uri(attachment_id: int) -> str:
    """Build the ``odoo://`` URI for an attachment."""
    return f'odoo://attachment/{attachment_id}'


def record_field_uri(model: str, record_id: int, field: str) -> str:
    """Build the ``odoo://`` URI for a single record field."""
    return f'odoo://record/{model}/{record_id}/{field}'


def file_digest(data_uri: str) -> str:
    """Return the short hash that names an embedded file in a reference."""
    return sha1(data_uri.encode(), usedforsecurity=False).hexdigest()[:12]


def omit_embedded_files(text: str, uri: str) -> str:
    """Replace the base64 files in ``text`` with references below the field ``uri``."""
    return EMBEDDED_FILE.sub(lambda match: f'{uri}#{file_digest(match[0])}', text)


def parse_uri(uri: str | None) -> tuple[str, dict[str, Any]] | None:
    """Parse an ``odoo://`` URI into a ``(kind, params)`` pair.

    :return: ``('attachment', ...)`` or ``('record_field', ...)``, or ``None``
        if the URI is missing, not an ``odoo`` scheme, or malformed.
    """
    if uri and (parsed := urlparse(uri)).scheme == 'odoo':
        parts = [p for p in parsed.path.split('/') if p]
        if parsed.netloc == 'attachment' and len(parts) == 1:
            try:
                return (
                    'attachment',
                    {'attachment_id': int(parts[0])},
                )
            except ValueError:
                return None
        if parsed.netloc == 'record' and len(parts) == 3:
            try:
                return (
                    'record_field',
                    {
                        'model': parts[0],
                        'record_id': int(parts[1]),
                        'field': parts[2],
                    },
                )
            except ValueError:
                return None
    return None
