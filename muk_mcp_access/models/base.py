from __future__ import annotations

from odoo import models
from odoo.fields import Domain


class Base(models.AbstractModel):
    """Apply the MCP allowlist on top of the access rights of the user."""

    _inherit = 'base'

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _access_domain(self, operation: str) -> Domain:
        """Restrict the domain to the models and records exposed via MCP."""
        domain = super()._access_domain(operation)
        if 'mcp_access' not in self.env.context:
            return domain
        access = self.env['muk_mcp_access.model']
        category = 'read' if operation == 'read' else 'write'
        if not access._is_model_allowed(self._name, category):
            return Domain.FALSE
        return domain & Domain(access._get_model_domain(self._name) or [])
