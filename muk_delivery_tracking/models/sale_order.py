from __future__ import annotations

from odoo import api, fields, models

from odoo.addons.muk_delivery_tracking.tools.states import (
    TRACKING_STATES,
    summarize_states,
)


class SaleOrder(models.Model):
    """Show the shipment status of the deliveries on the sales order."""

    _inherit = 'sale.order'

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    carrier_tracking_state = fields.Selection(
        compute='_compute_carrier_tracking_state',
        selection=TRACKING_STATES,
        string='Shipment Status',
        compute_sudo=True,
    )

    # ----------------------------------------------------------
    # Compute
    # ----------------------------------------------------------

    @api.depends('picking_ids.carrier_tracking_state')
    def _compute_carrier_tracking_state(self) -> None:
        """Summarize the shipment states of the deliveries."""
        for order in self:
            order.carrier_tracking_state = summarize_states(
                order.picking_ids.mapped('carrier_tracking_state')
            )
