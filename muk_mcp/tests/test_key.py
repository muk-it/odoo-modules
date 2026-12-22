import secrets

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import common, new_test_user


class TestMcpKey(common.TransactionCase):

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key_model = cls.env['muk_mcp.key']
        cls.raw_token = secrets.token_urlsafe(32)
        cls.key = cls.key_model.create({
            'name': 'Test Key',
            'user_id': cls.env.user.id,
            'key_hash': cls.key_model._hash_key(cls.raw_token),
            'key_prefix': cls.raw_token[:8],
            'rate_limit': 10,
        })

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

    def test_scope_default_is_write(self):
        self.assertEqual(self.key.scope, 'write')

    def test_rate_limit(self):
        for _i in range(10):
            self.assertTrue(self.key._check_rate_limit())
        self.assertFalse(self.key._check_rate_limit())

    def test_users_cannot_change_whom_a_key_authenticates(self):
        user = new_test_user(self.env, login='mcp_key_user', groups='base.group_user')
        own_key = self.key_model.create({
            'name': 'Own Key',
            'user_id': user.id,
            'key_hash': self.key_model._hash_key('own-token'),
        })
        self.uid = user.id
        attempts = [
            (own_key, {'user_id': self.key.user_id.id}),
            (self.key, {'user_id': user.id}),
            (self.key, {'key_hash': own_key.key_hash}),
        ]
        for key, values in attempts:
            with self.subTest(values=values), self.assertRaises(AccessError):
                self.env.user.write({'mcp_key_ids': [Command.update(key.id, values)]})
        with self.assertRaises(AccessError):
            own_key.with_user(user).write({'user_id': self.key.user_id.id})
        self.assertEqual(own_key.sudo().user_id, user)
