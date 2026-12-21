from __future__ import annotations

import logging
import re
from typing import Any

from werkzeug.datastructures import WWWAuthenticate
from werkzeug.exceptions import HTTPException, Unauthorized
from werkzeug.routing import Rule

from odoo import models
from odoo.http import request

from odoo.addons.muk_mcp.tools.common import MCP_CORS_REQUEST_HEADERS, MCP_ENDPOINT

_logger = logging.getLogger(__name__)


class IrHttp(models.AbstractModel):
    """Add the ``mcp`` bearer auth method and the MCP CORS preflight headers."""

    _inherit = 'ir.http'

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @classmethod
    def _get_mcp_challenge(cls, token: str | None) -> WWWAuthenticate:
        """Return the ``WWW-Authenticate`` challenge of a rejected MCP request."""
        return WWWAuthenticate('bearer')

    @classmethod
    def _authenticate_mcp_token(cls, token: str) -> str | None:
        """Switch the request to the user of the MCP key ``token``.

        :return: the key's name, or ``None`` when no active key matches
        """
        if not (key := request.env['muk_mcp.key'].sudo().authenticate(token)):
            return None
        request.update_env(user=key.user_id.id)
        request._mcp_key = key
        return key.name

    @classmethod
    def _auth_method_mcp(cls, routing: dict[str, Any]) -> None:
        """Authenticate the request from its bearer token.

        :raise werkzeug.exceptions.Unauthorized: when the bearer token is missing
            or matches no credential
        """
        header = request.httprequest.headers.get('Authorization', '')
        match = re.match(r'^bearer\s+(.+)$', header, re.IGNORECASE)
        token = match and match.group(1).strip()
        if not (name := token and cls._authenticate_mcp_token(token)):
            if token:
                _logger.info(
                    'MCP authentication failed for key %s from %s',
                    token[:8],
                    request.httprequest.remote_addr,
                )
            raise Unauthorized(www_authenticate=cls._get_mcp_challenge(token))
        if (
            request.env['ir.config_parameter']
            .sudo()
            .get_bool(
                'muk_mcp.annotate_messages',
                True,
            )
        ):
            request.update_context(mcp_name=name)
        request.session.can_save = False

    @classmethod
    def _pre_dispatch(cls, rule: Rule, args: dict[str, Any]) -> None:
        """Allow the MCP transport headers on the endpoint's CORS preflight."""
        try:
            super()._pre_dispatch(rule, args)
        except HTTPException:
            if request.httprequest.path == MCP_ENDPOINT:
                request.future_response.headers.set(
                    'Access-Control-Allow-Headers',
                    MCP_CORS_REQUEST_HEADERS,
                )
            raise
