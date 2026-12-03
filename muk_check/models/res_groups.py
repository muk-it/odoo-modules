from __future__ import annotations

from odoo import api, models


class ResGroups(models.Model):
    """Record administrator rights granted or removed through a group."""

    _inherit = 'res.groups'

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def MEMBERSHIP_FIELDS(self) -> set[str]:
        """Return the fields whose change can change who is an administrator."""
        return {'user_ids', 'implied_ids', 'implied_by_ids'}

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list: list[dict]) -> ResGroups:
        """Create the groups and record the administrators they make."""
        if not any(self.MEMBERSHIP_FIELDS & vals.keys() for vals in vals_list):
            return super().create(vals_list)
        with self.env['muk_check.event']._track_admin_changes():
            return super().create(vals_list)

    def write(self, vals: dict) -> bool:
        """Write the groups and record the administrator changes of their users."""
        if not self.MEMBERSHIP_FIELDS & vals.keys():
            return super().write(vals)
        with self.env['muk_check.event']._track_admin_changes():
            return super().write(vals)

    def unlink(self) -> bool:
        """Delete the groups and record the administrators they took away."""
        with self.env['muk_check.event']._track_admin_changes():
            return super().unlink()
