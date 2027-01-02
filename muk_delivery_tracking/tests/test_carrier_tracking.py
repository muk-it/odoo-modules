from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import Command, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.mail.tests.common import MockEmail
from odoo.addons.muk_delivery_tracking.models.stock_picking import StockPicking
from odoo.addons.stock_delivery.models.delivery_carrier import DeliveryCarrier


def _event(state: str, description: str = '', day: int = 1) -> dict:
    """Build an event the way a provider reports it."""
    return {
        'state': state,
        'date': datetime(2026, 12, day, 9, 30),
        'code': state.upper(),
        'description': description or state,
        'location': 'Wien',
    }


@tagged('post_install', '-at_install')
class TestCarrierTracking(MockEmail, HttpCase):
    """Test following the parcels of a delivery at a carrier."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        """Create a carrier whose reports come from ``cls.reports``."""
        super().setUpClass()
        cls.reports = {}
        cls.salesperson = new_test_user(
            cls.env, 'tracking_sales', 'sales_team.group_sale_salesman'
        )
        cls.partner = cls.env['res.partner'].create(
            {'name': 'Tracking Customer', 'email': 'customer@example.com'}
        )
        cls.product = cls.env['product.product'].create(
            {'name': 'Tracked Product', 'type': 'consu', 'weight': 1.0}
        )
        cls.carrier = cls.env['delivery.carrier'].create(
            {
                'name': 'Tracked Carrier',
                'delivery_type': 'fixed',
                'product_id': cls.env['product.product']
                .create({'name': 'Tracked Delivery', 'type': 'service'})
                .id,
            }
        )
        cls.startClassPatcher(
            patch.object(
                DeliveryCarrier,
                '_fixed_get_tracking_events',
                lambda _carrier, number: cls._report(number),
                create=True,
            )
        )
        cls.startClassPatcher(patch.object(StockPicking, '_commit_carrier_tracking'))

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @classmethod
    def _report(cls, number: str) -> list[dict]:
        """Return the events of the parcel, or raise the error set for it."""
        report = cls.reports.get(number, [])
        if isinstance(report, Exception):
            raise report
        return report

    def _ship(self, reference: str) -> models.BaseModel:
        """Return the validated delivery of an order with the tracking reference."""
        order = self.env['sale.order'].create(
            {
                'partner_id': self.partner.id,
                'user_id': self.salesperson.id,
                'carrier_id': self.carrier.id,
                'order_line': [Command.create({'product_id': self.product.id})],
            }
        )
        order.action_confirm()
        picking = order.picking_ids
        picking.move_ids.write({'quantity': 1, 'picked': True})
        picking.button_validate()
        picking.carrier_tracking_ref = reference
        return picking

    def _run_cron(self) -> None:
        """Run the scheduled update."""
        self.env.ref(
            'muk_delivery_tracking.ir_cron_update_carrier_tracking'
        ).method_direct_trigger()
        self.env.invalidate_all()

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_history_follows_the_tracking_reference(self):
        picking = self._ship('A1, A2,,A1')
        self.assertEqual(picking.carrier_tracking_state, 'registered')
        self.reports.update(A1=[_event('exception')], A2=[_event('in_transit')])
        picking.action_update_carrier_tracking()
        events = picking.carrier_tracking_event_ids
        self.assertEqual(set(events.mapped('tracking_number')), {'A1', 'A2'})
        picking.carrier_tracking_ref = 'A2,A3'
        self.assertEqual(picking.carrier_tracking_event_ids.tracking_number, 'A2')
        self.assertIn(picking.carrier_tracking_event_ids, events)
        self.assertEqual(picking.carrier_tracking_state, 'registered')
        picking.carrier_tracking_ref = False
        self.assertFalse(picking.carrier_tracking_event_ids)
        self.assertFalse(picking.carrier_tracking_state)

    def test_untracked_deliveries_have_no_status(self):
        self.carrier.tracking_updates = False
        self.assertFalse(self._ship('A1').carrier_tracking_state)
        self.carrier.tracking_updates = True
        picking = self._ship('A1')
        self.assertTrue(picking.carrier_tracking_state)
        self.carrier.delivery_type = 'base_on_rule'
        picking.carrier_tracking_ref = 'A1,A2'
        self.assertFalse(picking.carrier_tracking_state)

    def test_state_summarizes_the_parcels(self):
        picking = self._ship('A1,A2')
        for first, second, expected in (
            ('in_transit', 'registered', 'registered'),
            ('in_transit', 'out_for_delivery', 'in_transit'),
            ('exception', 'in_transit', 'exception'),
            ('delivered', 'pickup', 'pickup'),
            ('delivered', 'delivered', 'delivered'),
        ):
            with self.subTest(first=first, second=second):
                picking.carrier_tracking_ref = False
                picking.carrier_tracking_ref = 'A1,A2'
                self.reports.update(A1=[_event(first)], A2=[_event(second)])
                picking.action_update_carrier_tracking()
                self.assertEqual(picking.carrier_tracking_state, expected)
                self.assertEqual(picking.sale_id.carrier_tracking_state, expected)

    def test_history_is_replaced_and_never_lost(self):
        picking = self._ship('A1')
        self.reports['A1'] = [_event('registered'), _event('in_transit', day=2)]
        picking.action_update_carrier_tracking()
        events = picking.carrier_tracking_event_ids
        self.assertEqual(len(events), 2)
        picking.action_update_carrier_tracking()
        self.assertEqual(picking.carrier_tracking_event_ids, events)
        self.reports['A1'] = []
        picking.action_update_carrier_tracking()
        self.assertEqual(picking.carrier_tracking_event_ids, events)
        self.reports['A1'] = [
            _event('registered'),
            _event('in_transit', day=2),
            _event('delivered', day=3),
        ]
        picking.action_update_carrier_tracking()
        self.env.invalidate_all()
        self.assertEqual(
            picking.carrier_tracking_event_ids.mapped('state'),
            ['delivered', 'in_transit', 'registered'],
        )

    def test_problem_creates_an_activity_for_the_salesperson(self):
        picking = self._ship('A1,A2')
        self.reports.update(
            A1=[_event('exception', 'Address <not> found')], A2=[_event('in_transit')]
        )
        picking.action_update_carrier_tracking()
        picking.action_update_carrier_tracking()
        activity = picking.activity_ids
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.user_id, self.salesperson)
        self.assertIn('A1: Address &lt;not&gt; found', activity.note)
        self.assertNotIn('A2', activity.note)

    def test_customer_gets_the_email_chosen_for_the_status(self):
        self.env.company.email = 'shipping@example.com'
        texts = {
            'in_transit': 'is on its way to you',
            'out_for_delivery': 'is out for delivery',
            'pickup': 'is ready for pickup',
            'delivered': 'has been delivered',
            'exception': 'there is a problem with the delivery',
            'returned': 'is being returned to us',
        }
        for state, text in texts.items():
            for chosen in (True, False):
                with self.subTest(state=state, chosen=chosen):
                    self.carrier.write(
                        {
                            'tracking_mail_%s_id' % other: self.env.ref(
                                'muk_delivery_tracking.mail_template_%s' % other
                            ).id
                            if (other == state) == chosen
                            else False
                            for other in texts
                        }
                    )
                    picking = self._ship('A1')
                    self.reports['A1'] = [_event(state)]
                    picking.with_user(self.salesperson).action_update_carrier_tracking()
                    picking.with_user(self.salesperson).action_update_carrier_tracking()
                    message = picking.message_ids.filtered(
                        lambda message: message.partner_ids == self.partner
                    )
                    self.assertEqual(len(message), int(chosen))
                    if chosen:
                        self.assertIn(text, message.body)
                        self.assertIn('shipping@example.com', message.email_from)

    def test_shipments_from_before_the_tracking_send_no_email(self):
        self.carrier.write(
            {
                'tracking_updates': False,
                'tracking_mail_delivered_id': self.env.ref(
                    'muk_delivery_tracking.mail_template_delivered'
                ).id,
            }
        )
        picking = self._ship('A1')
        self.carrier.tracking_updates = True
        self.reports['A1'] = [_event('delivered')]
        self._run_cron()
        self.assertEqual(picking.carrier_tracking_state, 'delivered')
        self.assertNotIn(self.partner, picking.message_ids.partner_ids)

    def test_cron_updates_the_shipments_on_their_way(self):
        failing, moving, delivered, old = (
            self._ship(reference) for reference in ('F1', 'M1', 'D1', 'O1')
        )
        self.reports['D1'] = [_event('delivered')]
        delivered.action_update_carrier_tracking()
        delivered.carrier_tracking_date = checked = datetime(2026, 1, 1)
        old.date_done = fields.Datetime.now() - timedelta(days=31)
        self.carrier.tracking_mail_in_transit_id = self.env.ref(
            'muk_delivery_tracking.mail_template_in_transit'
        )
        self.reports.update(
            F1=UserError('Carrier offline'),
            M1=[_event('in_transit')],
            O1=[_event('in_transit')],
        )
        with (
            self.mock_mail_gateway(),
            self.assertLogs('odoo.addons.muk_delivery_tracking', 'WARNING') as logs,
        ):
            self._run_cron()
        self.assertIn(failing.name, ''.join(logs.output))
        self.assertTrue(failing.carrier_tracking_date)
        self.assertEqual(moving.carrier_tracking_state, 'in_transit')
        self.assertEqual(
            moving.message_ids.notification_ids.filtered(
                lambda notification: notification.res_partner_id == self.partner
            ).notification_status,
            'sent',
        )
        self.assertEqual(delivered.carrier_tracking_date, checked)
        self.assertEqual(old.carrier_tracking_state, 'registered')

    def test_cron_continues_later_when_the_time_is_up(self):
        first, second = self._ship('A1'), self._ship('A2')
        self.reports.update(A1=[_event('in_transit')], A2=[_event('in_transit')])
        triggers = self.env['ir.cron.trigger'].search([])
        with patch.object(StockPicking, 'CARRIER_TRACKING_SECONDS', -1):
            self._run_cron()
        self.assertEqual(first.carrier_tracking_state, 'in_transit')
        self.assertEqual(second.carrier_tracking_state, 'registered')
        self.assertEqual(
            (self.env['ir.cron.trigger'].search([]) - triggers).cron_id,
            self.env.ref('muk_delivery_tracking.ir_cron_update_carrier_tracking'),
        )
        self._run_cron()
        self.assertEqual(second.carrier_tracking_state, 'in_transit')

    def test_carrier_errors_reach_the_user(self):
        picking = self._ship('A1')
        self.reports['A1'] = UserError('Carrier offline')
        with self.assertRaisesRegex(UserError, 'Carrier offline'):
            picking.action_update_carrier_tracking()

    def test_access(self):
        picking = self._ship('A1')
        self.reports['A1'] = [_event('in_transit')]
        picking.with_user(self.salesperson).action_update_carrier_tracking()
        event = picking.carrier_tracking_event_ids
        self.assertEqual(event.with_user(self.salesperson).state, 'in_transit')
        with self.assertRaises(AccessError):
            event.with_user(self.salesperson).unlink()
        user = new_test_user(self.env, 'tracking_user', 'base.group_user')
        with self.assertRaises(AccessError):
            picking.with_user(user).action_update_carrier_tracking()
        stranger = new_test_user(
            self.env,
            'tracking_stranger',
            'stock.group_stock_user',
            company_id=self.env['res.company'].create({'name': 'Other Company'}).id,
        )
        self.assertFalse(
            self.env['muk_delivery_tracking.event']
            .with_user(stranger)
            .search([('id', '=', event.id)])
        )

    def test_portal_shows_the_history(self):
        picking = self._ship('A1')
        self.reports['A1'] = [_event('in_transit', 'Left the parcel center')]
        picking.action_update_carrier_tracking()
        page = self.url_open(picking.sale_id.get_portal_url()).text
        self.assertIn('In Transit', page)
        self.assertIn('Left the parcel center', page)
