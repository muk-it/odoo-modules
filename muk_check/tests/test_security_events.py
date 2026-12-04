from __future__ import annotations

from collections.abc import Callable

from odoo import SUPERUSER_ID, Command, http, models
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.base.models.res_users import name_selection_groups


@tagged('post_install', '-at_install')
class TestAdminEvents(TransactionCase):
    """Record administrator rights granted or removed through users and groups."""

    @classmethod
    def setUpClass(cls) -> None:
        """Prepare an administrator who makes the changes and the admin groups."""
        super().setUpClass()
        cls.admin = new_test_user(
            cls.env, 'event_admin', 'base.group_system,base.group_partner_manager'
        )
        cls.system = cls.env.ref('base.group_system')
        cls.manager = cls.env.ref('base.group_erp_manager')

    def _new_events(self, change: Callable, *args) -> list[tuple]:
        """Run the change and return the events it recorded."""
        last = self.env['muk_check.event'].search([], limit=1).id
        change(*args)
        events = self.env['muk_check.event'].search([('id', '>', last)])
        return [
            (event.type, event.target_user_id.login, event.group_id, event.user_id)
            for event in events.sorted('id')
        ]

    def _group(self, **values) -> models.BaseModel:
        """Create a group as the administrator."""
        return (
            self.env['res.groups']
            .with_user(self.admin)
            .create({'name': 'Event Test Group', **values})
        )

    def _implying_group(self) -> models.BaseModel:
        """Create a group that implies the system group."""
        return self._group(implied_ids=[Command.link(self.system.id)])

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_membership_changes(self):
        nothing = self.env['res.groups'].browse
        system, manager = self.system, self.manager
        unrelated = self.env.ref('base.group_multi_company')
        cases = [
            (
                'user gets system',
                nothing,
                lambda user, start: user.write(
                    {'groups_id': [Command.link(system.id)]}
                ),
                [('admin_granted', system)],
            ),
            (
                'user gets access rights',
                nothing,
                lambda user, start: user.write(
                    {'groups_id': [Command.link(manager.id)]}
                ),
                [('admin_granted', manager)],
            ),
            (
                'user gets a group that implies system',
                nothing,
                lambda user, start: user.write(
                    {'groups_id': [Command.link(self._implying_group().id)]}
                ),
                [('admin_granted', system)],
            ),
            (
                'user form sets the settings level',
                nothing,
                lambda user, start: user.write(
                    {name_selection_groups((manager | system).ids): system.id}
                ),
                [('admin_granted', system)],
            ),
            (
                'group that implies system is created with the user',
                nothing,
                lambda user, start: self._group(
                    implied_ids=[Command.link(system.id)],
                    users=[Command.link(user.id)],
                ),
                [('admin_granted', system)],
            ),
            (
                'system group gets the user',
                nothing,
                lambda user, start: system.with_user(self.admin).write(
                    {'users': [Command.link(user.id)]}
                ),
                [('admin_granted', system)],
            ),
            (
                'group of the user starts to imply system',
                self._group,
                lambda user, start: start.write(
                    {'implied_ids': [Command.link(system.id)]}
                ),
                [('admin_granted', system)],
            ),
            (
                'user gets an unrelated group',
                nothing,
                lambda user, start: user.write(
                    {'groups_id': [Command.link(unrelated.id)]}
                ),
                [],
            ),
            (
                'user loses system',
                lambda: system,
                lambda user, start: user.write(
                    {'groups_id': [Command.unlink(system.id)]}
                ),
                [('admin_removed', system)],
            ),
            (
                'user goes down to access rights',
                lambda: system,
                lambda user, start: user.write(
                    {
                        'groups_id': [
                            Command.unlink(system.id),
                            Command.link(manager.id),
                        ]
                    }
                ),
                [('admin_removed', system)],
            ),
            (
                'system group drops the user',
                lambda: system,
                lambda user, start: start.write({'users': [Command.unlink(user.id)]}),
                [('admin_removed', system)],
            ),
        ]
        for index, (label, start, change, expected) in enumerate(cases):
            with self.subTest(label):
                user = new_test_user(self.env, f'event_user_{index}', 'base.group_user')
                groups = start()
                user.groups_id |= groups
                events = self._new_events(
                    change, user.with_user(self.admin), groups.with_user(self.admin)
                )
                self.assertEqual(
                    events,
                    [(kind, user.login, group, self.admin) for kind, group in expected],
                )

    def test_user_created_as_administrator(self):
        events = self._new_events(
            self.env['res.users'].with_user(self.admin).create,
            {
                'name': 'New Administrator',
                'login': 'event_new_admin',
                'groups_id': [Command.set([self.system.id])],
            },
        )
        self.assertEqual(
            events, [('admin_granted', 'event_new_admin', self.system, self.admin)]
        )

    def test_log_is_read_only(self):
        event = self.env['muk_check.event']._record([{'type': 'superuser'}])
        user = new_test_user(self.env, 'event_internal', 'base.group_user')
        self.assertIn(
            event, self.env['muk_check.event'].with_user(self.admin).search([])
        )
        with self.assertRaises(AccessError):
            self.env['muk_check.event'].with_user(user).search([])
        for operation in (lambda: event.write({'type': 'admin_granted'}), event.unlink):
            with self.assertRaises(UserError):
                operation()
        self.assertEqual(event.type, 'superuser')

    def test_rules_report_recent_events(self):
        rules = [
            self.env.ref('muk_check.rule_accounts_superuser_mode'),
            self.env.ref('muk_check.rule_accounts_admin_granted'),
        ]
        self.env.cr.execute(
            'UPDATE muk_check_event SET create_date = %s', ['2000-01-01']
        )
        self.env['muk_check.event'].invalidate_model(['create_date'])
        for rule in rules:
            rule.action_run_rule()
            self.assertEqual(rule.state, 'passed')
        self.env['muk_check.event'].with_user(self.admin)._record(
            [{'type': 'superuser'}]
        )
        granted = new_test_user(self.env, 'event_rule_admin', 'base.group_system')
        for rule, detail in zip(rules, [self.admin, granted], strict=True):
            rule.action_run_rule()
            self.assertEqual(rule.state, 'failed')
            self.assertEqual(rule.finding_ids.mapped('detail'), [detail.name])


@tagged('post_install', '-at_install')
class TestSuperuserEvents(HttpCase):
    """Record the switch to superuser mode through the real route."""

    readonly_enabled = False

    def test_become(self):
        admin = new_test_user(self.env, 'become_admin', 'base.group_system')
        user = new_test_user(self.env, 'become_user', 'base.group_user')
        cases = [
            (admin, SUPERUSER_ID, [('superuser', admin, '127.0.0.1')]),
            (user, user.id, []),
        ]
        for person, uid, expected in cases:
            with self.subTest(person.login):
                last = self.env['muk_check.event'].search([], limit=1).id
                session = self.authenticate(person.login, person.login)
                self.url_open('/web/become', allow_redirects=False).raise_for_status()
                self.assertEqual(http.root.session_store.get(session.sid)['uid'], uid)
                events = self.env['muk_check.event'].search([('id', '>', last)])
                self.assertEqual(
                    [(event.type, event.user_id, event.ip_address) for event in events],
                    expected,
                )

    def test_superuser_changes_name_the_real_user(self):
        admin = new_test_user(self.env, 'become_admin', 'base.group_system')
        user = new_test_user(self.env, 'become_user', 'base.group_user')
        self.authenticate(admin.login, admin.login)
        self.url_open('/web/become', allow_redirects=False).raise_for_status()
        self.make_jsonrpc_request(
            '/web/dataset/call_kw/res.users/write',
            {
                'model': 'res.users',
                'method': 'write',
                'args': [
                    [user.id],
                    {'groups_id': [Command.link(self.env.ref('base.group_system').id)]},
                ],
                'kwargs': {},
            },
        )
        event = self.env['muk_check.event'].search([], limit=1)
        self.assertEqual(
            (event.type, event.target_user_id, event.user_id),
            ('admin_granted', user, admin),
        )
