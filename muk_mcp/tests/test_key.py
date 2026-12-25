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

    def test_keys_can_be_revoked_by_their_owner_but_never_changed(self):
        owner = new_test_user(self.env, login='mcp_owner', groups='base.group_user')
        other = new_test_user(self.env, login='mcp_other', groups='base.group_user')
        key = self.key_model.create({
            'name': 'Own Key',
            'user_id': owner.id,
            'key_hash': self.key_model._hash_key('own-token'),
        })
        commands = (
            Command.create({'name': 'Forged', 'key_hash': 'forged'}),
            Command.update(key.id, {'rate_limit': 0}),
        )
        for writer in (owner, self.env.ref('base.user_admin')):
            for command in commands:
                with self.subTest(writer=writer.login, command=command):
                    with self.assertRaises(AccessError):
                        owner.with_user(writer).write({'mcp_key_ids': [command]})
            with self.subTest(writer=writer.login), self.assertRaises(AccessError):
                key.with_user(writer).write({'rate_limit': 0})
        with self.assertRaises(AccessError):
            key.with_user(other).unlink()
        key.with_user(owner).unlink()
        self.assertFalse(key.exists())
