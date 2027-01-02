from __future__ import annotations

from odoo import fields, models

from odoo.addons.muk_delivery_tracking.tools.states import TRACKING_STATES


class TrackingEvent(models.Model):
    """Hold one entry of the history a carrier reports for a parcel."""

    _name = 'muk_delivery_tracking.event'
    _description = 'Tracking Event'
    _explanation = (
        'One step in the journey of a parcel as the carrier reported it: when '
        'and where it happened, what happened and the status it led to.'
    )
    _rec_name = 'description'
    _order = 'date desc, id desc'

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    picking_id = fields.Many2one(
        comodel_name='stock.picking',
        string='Transfer',
        readonly=True,
        required=True,
        index=True,
        ondelete='cascade',
    )

    tracking_number = fields.Char(
        string='Tracking Number',
        readonly=True,
        required=True,
    )

    date = fields.Datetime(
        string='Date',
        readonly=True,
    )

    state = fields.Selection(
        selection=TRACKING_STATES,
        string='Status',
        readonly=True,
        required=True,
    )

    code = fields.Char(
        string='Carrier Code',
        readonly=True,
    )

    description = fields.Char(
        string='Description',
        readonly=True,
    )

    location = fields.Char(
        string='Location',
        readonly=True,
    )
