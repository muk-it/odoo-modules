from __future__ import annotations

from odoo import api, fields, models


class DeliveryCarrier(models.Model):
    """Ask the carrier for the status of a parcel."""

    _inherit = 'delivery.carrier'

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    supports_tracking_updates = fields.Boolean(
        compute='_compute_supports_tracking_updates',
        string='Supports Status Updates',
    )

    tracking_updates = fields.Boolean(
        string='Status Updates',
        help=(
            'Regularly ask the carrier for the status of the shipped parcels '
            'and show it on the delivery order, on the sales order and in the '
            'customer portal.'
        ),
        default=True,
    )

    tracking_mail_in_transit_id = fields.Many2one(
        comodel_name='mail.template',
        string='In Transit',
        help='Sent to the customer when the shipment is on its way.',
        domain=[('model', '=', 'stock.picking')],
        ondelete='set null',
    )

    tracking_mail_out_for_delivery_id = fields.Many2one(
        comodel_name='mail.template',
        string='Out for Delivery',
        help='Sent to the customer when the shipment is out for delivery.',
        domain=[('model', '=', 'stock.picking')],
        ondelete='set null',
    )

    tracking_mail_pickup_id = fields.Many2one(
        comodel_name='mail.template',
        string='Ready for Pickup',
        help='Sent to the customer when the shipment is ready for pickup.',
        domain=[('model', '=', 'stock.picking')],
        ondelete='set null',
    )

    tracking_mail_delivered_id = fields.Many2one(
        comodel_name='mail.template',
        string='Delivered',
        help='Sent to the customer when the shipment is delivered.',
        domain=[('model', '=', 'stock.picking')],
        ondelete='set null',
    )

    tracking_mail_exception_id = fields.Many2one(
        comodel_name='mail.template',
        string='Problem',
        help='Sent to the customer when the shipment has a problem.',
        domain=[('model', '=', 'stock.picking')],
        ondelete='set null',
    )

    tracking_mail_returned_id = fields.Many2one(
        comodel_name='mail.template',
        string='Returned',
        help='Sent to the customer when the shipment is returned.',
        domain=[('model', '=', 'stock.picking')],
        ondelete='set null',
    )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _get_tracking_events(self, tracking_number: str) -> list[dict]:
        """Return the history of a parcel, the oldest event first.

        A provider implements ``_<delivery_type>_get_tracking_events``. An
        event has a ``state``, and optionally a naive UTC ``date``, a ``code``,
        a ``description`` and a ``location``.
        """
        return getattr(self, '_%s_get_tracking_events' % self.delivery_type)(
            tracking_number
        )

    # ----------------------------------------------------------
    # Compute
    # ----------------------------------------------------------

    @api.depends('delivery_type')
    def _compute_supports_tracking_updates(self) -> None:
        """Support status updates for the providers that implement them."""
        for carrier in self:
            carrier.supports_tracking_updates = hasattr(
                carrier, '_%s_get_tracking_events' % carrier.delivery_type
            )
