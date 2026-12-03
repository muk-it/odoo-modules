from __future__ import annotations

from odoo import api, models

from odoo.addons.base.models.res_users import is_reified_group


class ResUsers(models.Model):
    """Record administrator rights granted or removed through a user."""

    _inherit = 'res.users'

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list: list[dict]) -> ResUsers:
        """Create the users and record those who start as administrators."""
        with self.env['muk_check.event']._track_admin_changes():
            return super().create(vals_list)

    def write(self, vals: dict) -> bool:
        """Write the users and record their administrator changes."""
        if not any(name == 'groups_id' or is_reified_group(name) for name in vals):
            return super().write(vals)
        with self.env['muk_check.event']._track_admin_changes():
            return super().write(vals)
