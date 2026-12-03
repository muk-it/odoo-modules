from __future__ import annotations

from unittest.mock import patch

from lxml import etree

from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestFailedListViewCache(TransactionCase):
    """Test that the failed-list view cache respects user-dependent buttons."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        """Create a routing rule, a plain user, a router and a manager."""
        super().setUpClass()

        cls.model_res_partner = cls.env.ref('base.model_res_partner')
        cls.view = cls.env.ref('muk_mail_route.view_mail_message_failed_list')

        cls.configuration = cls.env['muk_mail_route.configuration'].create(
            {
                'name': 'Cache Partner',
                'model_id': cls.model_res_partner.id,
                'route_type': 'new',
            }
        )

        cls.user_plain = new_test_user(cls.env, 'plain_user', groups='base.group_user')
        cls.user_router = new_test_user(
            cls.env,
            'router_user',
            groups='base.group_user,muk_mail_route.group_mail_route_user',
        )
        cls.user_manager = new_test_user(
            cls.env,
            'mgr_user',
            groups='base.group_user,base.group_erp_manager',
        )

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_view_cache_not_seeded_by_plain_user(self):
        self.env['mail.message'].with_user(self.user_plain).get_view(
            self.view.id, 'list'
        )
        arch = (
            self.env['mail.message']
            .with_user(self.user_router)
            .get_view(self.view.id, 'list')['arch']
        )
        self.assertIn('default_configuration_id', arch)

    def test_routing_buttons_follow_the_router_group(self):
        names = {
            'Route',
            *self.env['muk_mail_route.configuration'].search([]).mapped('name'),
        }
        for user, routes in (
            (self.user_plain, False),
            (self.user_router, True),
            (self.user_manager, True),
        ):
            with self.subTest(user=user.login):
                arch = etree.fromstring(
                    self.env['mail.message']
                    .with_user(user)
                    .get_view(self.view.id, 'list')['arch']
                )
                self.assertEqual(
                    {
                        node.get('string')
                        for node in arch.xpath(
                            ".//button[@name='action_route_message']"
                        )
                    },
                    names if routes else set(),
                )

    def test_one_button_is_injected_per_configuration(self):
        second = self.env['muk_mail_route.configuration'].create(
            {
                'name': 'Cache Partner Two',
                'model_id': self.model_res_partner.id,
                'route_type': 'search',
            }
        )
        arch = etree.fromstring(
            self.env['mail.message']
            .with_user(self.user_manager)
            .get_view(self.view.id, 'list')['arch']
        )
        contexts = [
            node.get('context')
            for node in arch.xpath(".//button[@name='action_route_message']")
            if node.get('context')
        ]
        for configuration in self.configuration + second:
            self.assertEqual(
                sum(str(configuration.id) in context for context in contexts),
                2,
            )

    def test_configurations_of_unreachable_models_are_skipped(self):
        self.env['muk_mail_route.configuration'].create(
            {
                'name': 'Container Rule',
                'model_id': self.env.ref(
                    'muk_mail_route.model_muk_mail_route_container'
                ).id,
                'route_type': 'search',
            }
        )
        reachable = self.env['ir.model.access']._get_allowed_models() - {
            'muk_mail_route.container'
        }
        with patch.object(
            type(self.env['ir.model.access']),
            '_get_allowed_models',
            return_value=reachable,
        ):
            arch = (
                self.env['mail.message']
                .with_user(self.user_manager)
                .get_view(self.view.id, 'list')['arch']
            )
        self.assertIn('Cache Partner', arch)
        self.assertNotIn('Container Rule', arch)
