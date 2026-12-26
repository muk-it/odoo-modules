from __future__ import annotations

from collections.abc import Iterator

from odoo import models
from odoo.exceptions import AccessError


class IrAccess(models.Model):
    """Keep the access caches of MCP calls apart from those of other calls."""

    _inherit = 'ir.access'

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _get_access_context(self) -> Iterator:
        """Add whether the MCP allowlist applies."""
        yield from super()._get_access_context()
        yield 'mcp_access' in self.env.context
        yield 'mcp_access_read' in self.env.context

    def _make_model_access_error(self, model_name: str, operation: str) -> AccessError:
        """Name the allowlist as the reason when it closes the model."""
        access = self.env['muk_mcp_access.model']
        if (
            'mcp_access' in self.env.context
            and operation != 'read'
            and not access._is_model_allowed(model_name, 'write')
        ):
            return AccessError(
                self.env._(
                    'Model %(model)r is not accessible via MCP.', model=model_name
                )
            )
        return super()._make_model_access_error(model_name, operation)
