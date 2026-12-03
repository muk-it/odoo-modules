from __future__ import annotations

from odoo import models


class ResGroups(models.Model):
    """Record administrator rights granted through a group."""

    _inherit = 'res.groups'

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    def write(self, vals: dict) -> bool:
        """Write the groups and record the administrator changes of their users."""
        if not {'users', 'implied_ids'} & vals.keys():
            return super().write(vals)
        with self.env['muk_check.event']._track_admin_changes():
            return super().write(vals)
