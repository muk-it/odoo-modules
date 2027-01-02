from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

from markupsafe import Markup

from odoo import Command, _, api, fields, models

from odoo.addons.muk_delivery_tracking.tools.states import (
    FINAL_STATES,
    PROBLEM_STATES,
    TRACKING_STATES,
    summarize_states,
)

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    """Follow the parcels of a delivery at the carrier."""

    _inherit = 'stock.picking'

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def CARRIER_TRACKING_DAYS(self) -> int:
        """Return for how many days after shipping the carrier is asked."""
        return 30

    @property
    def CARRIER_TRACKING_SECONDS(self) -> int:
        """Return how long one run of the scheduled update asks the carriers."""
        return 10

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    carrier_tracking_event_ids = fields.One2many(
        comodel_name='muk_delivery_tracking.event',
        inverse_name='picking_id',
        string='Tracking History',
        readonly=True,
    )

    carrier_tracking_state = fields.Selection(
        selection=TRACKING_STATES,
        string='Shipment Status',
        readonly=True,
        copy=False,
        tracking=True,
    )

    carrier_tracking_date = fields.Datetime(
        string='Status Checked On',
        readonly=True,
        copy=False,
    )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _get_carrier_tracking_numbers(self) -> list[str]:
        """Return the tracking numbers the carrier can report a status for."""
        carrier = self.carrier_id
        if (
            self.picking_type_code != 'outgoing'
            or not carrier.supports_tracking_updates
            or not carrier.tracking_updates
        ):
            return []
        references = (self.carrier_tracking_ref or '').split(',')
        return list(dict.fromkeys(filter(None, map(str.strip, references))))

    def _get_carrier_tracking_status(self) -> dict[str, models.BaseModel]:
        """Return the last event of every tracking number, empty before the first."""
        events = self.carrier_tracking_event_ids.sorted('id')
        return {
            number: events.filtered_domain([('tracking_number', '=', number)])[-1:]
            for number in self._get_carrier_tracking_numbers()
        }

    def _set_carrier_tracking_events(self, number: str, events: list[dict]) -> None:
        """Replace the history of a tracking number when the carrier reports a new one.

        A carrier that has forgotten the parcel reports nothing, which keeps
        the known history.
        :param events: the event values, the oldest first
        """
        names = ('date', 'state', 'code', 'description', 'location')
        values = [{name: vals.get(name) or False for name in names} for vals in events]
        known = self.carrier_tracking_event_ids.filtered_domain(
            [('tracking_number', '=', number)]
        ).sorted('id')
        if values and values != [
            {name: event[name] for name in names} for event in known
        ]:
            self.carrier_tracking_event_ids = [
                *(Command.delete(event.id) for event in known),
                *(
                    Command.create({**vals, 'tracking_number': number})
                    for vals in values
                ),
            ]

    def _sync_carrier_tracking(self) -> None:
        """Summarize the tracking numbers and drop the history of removed ones."""
        for picking in self.sudo():
            status = picking._get_carrier_tracking_status()
            picking.carrier_tracking_event_ids.filtered(
                lambda event, status=status: event.tracking_number not in status
            ).unlink()
            picking.carrier_tracking_state = summarize_states(
                [event.state or 'registered' for event in status.values()]
            )

    def _update_carrier_tracking(self) -> None:
        """Ask the carrier for every parcel that is still on its way.

        :raise UserError: when the carrier cannot be reached or refuses
        """
        for picking in self:
            previous = picking.carrier_tracking_state
            for number, event in picking._get_carrier_tracking_status().items():
                if event.state not in FINAL_STATES:
                    picking._set_carrier_tracking_events(
                        number, picking.carrier_id._get_tracking_events(number)
                    )
            picking._sync_carrier_tracking()
            picking.carrier_tracking_date = fields.Datetime.now()
            if picking.carrier_tracking_state != previous:
                picking._notify_carrier_tracking_state(previous)

    def _notify_carrier_tracking_state(self, previous: str | bool) -> None:
        """Schedule an activity for a problem and email the customer.

        The delivery method holds an optional email template for every status.
        A shipment without a previous state was sent before it was tracked, so
        its customer is not informed about old news.
        """
        state = self.carrier_tracking_state
        if state in PROBLEM_STATES:
            self.activity_schedule(
                'mail.mail_activity_data_warning',
                summary=_('Check the shipment with the carrier'),
                note=Markup('<br/>').join(
                    '%s: %s' % (number, event.description or '')
                    for number, event in self._get_carrier_tracking_status().items()
                    if event.state in PROBLEM_STATES
                ),
                user_id=(self.user_id or self.sale_id.user_id).id,
            )
        template = previous and getattr(
            self.carrier_id, 'tracking_mail_%s_id' % state, False
        )
        if template:
            self.with_context(mail_notify_force_send=True).message_post_with_template(
                template.id,
                email_layout_xmlid='mail.mail_notification_light',
            )

    def _commit_carrier_tracking(self) -> None:
        """Keep the status of the shipments updated so far."""
        self.env.cr.commit()

    # ----------------------------------------------------------
    # Actions
    # ----------------------------------------------------------

    def action_update_carrier_tracking(self) -> None:
        """Ask the carrier for the current status of the shipment."""
        self.check_access_rights('write')
        self.check_access_rule('write')
        self.sudo()._update_carrier_tracking()

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    def write(self, vals: dict) -> bool:
        """Follow a changed tracking reference."""
        result = super().write(vals)
        if 'carrier_tracking_ref' in vals:
            self._sync_carrier_tracking()
        return result

    # ----------------------------------------------------------
    # Cron
    # ----------------------------------------------------------

    @api.model
    def _cron_update_carrier_tracking(self) -> None:
        """Update the shipments on their way, the longest unchecked first.

        A shipment that fails is logged and counts as checked, so it cannot
        block the others. A run that takes too long continues in the next one.
        """
        now = fields.Datetime.now()
        carriers = (
            self.env['delivery.carrier']
            .with_context(active_test=False)
            .search([('tracking_updates', '=', True)])
            .filtered('supports_tracking_updates')
        )
        pickings = self.search(
            [
                ('state', '=', 'done'),
                ('picking_type_code', '=', 'outgoing'),
                ('carrier_id', 'in', carriers.ids),
                ('carrier_tracking_ref', '!=', False),
                ('carrier_tracking_state', 'not in', FINAL_STATES),
                ('date_done', '>=', now - timedelta(days=self.CARRIER_TRACKING_DAYS)),
                '|',
                ('carrier_tracking_date', '=', False),
                ('carrier_tracking_date', '<', now - timedelta(hours=1)),
            ]
        ).sorted(
            lambda picking: (picking.carrier_tracking_date or datetime.min, picking.id)
        )
        deadline = time.monotonic() + self.CARRIER_TRACKING_SECONDS
        for index, picking in enumerate(pickings, start=1):
            try:
                with self.env.cr.savepoint():
                    picking._update_carrier_tracking()
            except Exception:
                _logger.warning(
                    'The shipment status of %s could not be updated.',
                    picking.name,
                    exc_info=True,
                )
                picking.carrier_tracking_date = now
            self._commit_carrier_tracking()
            if index < len(pickings) and time.monotonic() > deadline:
                self.env.ref(
                    'muk_delivery_tracking.ir_cron_update_carrier_tracking'
                )._trigger()
                break
