from __future__ import annotations

import secrets

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import common, tagged
from odoo.tests.common import new_test_user


@tagged('post_install', '-at_install')
class TestMcpKey(common.TransactionCase):
    """Verify API key authentication, default scope and rate-limit behaviour."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        """Create a rate limited key owned by the administrator."""
        super().setUpClass()
        cls.key_model = cls.env['muk_mcp.key']
        cls.key_user = cls.env.ref('base.user_admin')
        cls.raw_token = secrets.token_urlsafe(32)
        cls.key = cls.key_model.create(
            {
                'name': 'Test Key',
                'user_id': cls.key_user.id,
                'key_hash': cls.key_model._hash_key(cls.raw_token),
                'key_prefix': cls.raw_token[:8],
                'rate_limit': 10,
            },
        )

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_authenticate_valid_key(self):
        found = self.key_model.authenticate(self.raw_token)
        self.assertEqual(found.id, self.key.id)

    def test_authenticate_invalid_key(self):
        found = self.key_model.authenticate('bogus-token-that-does-not-exist')
        self.assertIsNone(found)

    def test_authenticate_updates_last_used(self):
        self.assertFalse(self.key.last_used)
        self.key_model.authenticate(self.raw_token)
        self.key.invalidate_recordset()
        self.assertTrue(self.key.last_used)
        self.env.cr.execute(
            "UPDATE muk_mcp_key SET last_used = last_used - INTERVAL '30 seconds' "
            'WHERE id = %s',
            [self.key.id],
        )
        self.key.invalidate_recordset()
        recent = self.key.last_used
        self.key_model.authenticate(self.raw_token)
        self.key.invalidate_recordset()
        self.assertEqual(self.key.last_used, recent)

    def test_rate_limit(self):
        for _i in range(10):
            self.assertTrue(self.key._check_rate_limit())
        self.assertFalse(self.key._check_rate_limit())

    def test_authenticate_archived_user_denied(self):
        user = new_test_user(
            self.env,
            login='mcp_archived_user',
            groups='base.group_user',
        )
        raw_token = secrets.token_urlsafe(32)
        self.key_model.create(
            {
                'name': 'Archive Key',
                'user_id': user.id,
                'key_hash': self.key_model._hash_key(raw_token),
                'key_prefix': raw_token[:8],
            },
        )
        self.assertTrue(self.key_model.authenticate(raw_token))
        user.with_user(self.env.ref('base.user_admin')).write({'active': False})
        self.assertFalse(self.key_model.authenticate(raw_token))

    def test_self_write_cannot_hijack_foreign_key(self):
        attacker = new_test_user(
            self.env,
            login='mcp_attacker',
            groups='base.group_user',
        )
        self.uid = attacker.id
        with self.assertRaises(AccessError):
            self.env.user.write(
                {
                    'mcp_key_ids': [
                        Command.update(self.key.id, {'user_id': self.env.uid}),
                    ],
                },
            )
        self.assertEqual(self.key.sudo().user_id, self.key_user)
        self.key.user_id = attacker
        with self.assertRaises(AccessError):
            self.key.with_user(attacker).user_id = self.key_user
        self.assertEqual(self.key.user_id, attacker)
