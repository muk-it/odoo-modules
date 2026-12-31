from __future__ import annotations

from odoo import models


class AIUsage(models.Model):
    """Tell the spend of the AI features of Odoo Enterprise apart."""

    _inherit = 'muk_ai.usage'

    # ----------------------------------------------------------
    # Defaults
    # ----------------------------------------------------------

    def _selection_purpose(self) -> list[tuple[str, str]]:
        """Add the AI features of Odoo Enterprise to the purposes of a spend."""
        return [*super()._selection_purpose(), ('odoo_ai', self.env._('Odoo AI'))]
