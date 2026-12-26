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
        """Restrict writes to the models and all access to the records exposed via MCP.

        Odoo itself reads company or sequence records and posts messages while
        it handles an exposed record, so both stay possible for closed models.
        """
        domain = super()._access_domain(operation)
        key = 'mcp_access_read' if operation == 'read' else 'mcp_access'
        if key not in self.env.context:
            return domain
        access = self.env['muk_mcp_access.model']
        notifies = self._name == 'mail.message' and operation == 'create'
        if (
            operation != 'read'
            and not notifies
            and not access._is_model_allowed(self._name, 'write')
        ):
            return Domain.FALSE
        return domain & Domain(access._get_model_domain(self._name) or [])

    def _load_records(self, data_list: list[dict], update: bool = False) -> Base:
        """Check the nested values of an import, which Odoo may write as superuser."""
        if 'mcp_access' in self.env.context:
            for data in data_list:
                self.env['muk_mcp.mixin']._mcp_assert_commands_allowed(
                    self._name, data['values']
                )
        return super()._load_records(data_list, update=update)
