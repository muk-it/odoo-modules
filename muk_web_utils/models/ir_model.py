from __future__ import annotations

from odoo import models


class IrModel(models.Model):
    """Open the records of a model from its technical form."""

    _inherit = 'ir.model'

    # ----------------------------------------------------------
    # Actions
    # ----------------------------------------------------------

    def action_open_list_view(self) -> dict:
        """Return a window action showing the model in its default list view."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': self.model,
            'views': [(False, 'list'), (False, 'form')],
        }
