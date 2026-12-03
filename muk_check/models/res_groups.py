from __future__ import annotations

from odoo import models


class ResGroups(models.Model):
    """Record administrator rights granted or removed through a group."""

    _inherit = 'res.groups'

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def MEMBERSHIP_FIELDS(self) -> set[str]:
        """Return the fields whose change can change who is an administrator."""
        return {'users', 'implied_ids'}

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    def write(self, vals: dict) -> bool:
        """Write the groups and record the administrator changes of their users."""
        if not self.MEMBERSHIP_FIELDS & vals.keys():
            return super().write(vals)
        with self.env['muk_check.event']._track_admin_changes():
            return super().write(vals)
