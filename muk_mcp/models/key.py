from __future__ import annotations

import hashlib
import secrets
from typing import Any

import psycopg2

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL
from odoo.tools.misc import mute_logger

from odoo.addons.muk_mcp.tools.common import TOOL_RUNNING
from odoo.addons.muk_mcp.tools.rate_limit import rate_limiter


class MCPKey(models.Model):
    """Hashed MCP API key with per-key scope and rate limit."""

    _name = 'muk_mcp.key'
    _description = 'MCP API Key'
    _allow_sudo_commands = False
    _auto = False

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    name = fields.Char(
        string='Label',
        required=True,
    )

    key_hash = fields.Char(
        string='Key Hash',
        readonly=True,
        index=True,
    )

    key_prefix = fields.Char(
        string='Key Prefix',
        readonly=True,
        help='First 8 characters of the key for identification.',
    )

    user_id = fields.Many2one(
        comodel_name='res.users',
        string='User',
        required=True,
        default=lambda self: self.env.user,
        index=True,
        ondelete='cascade',
    )

    scope = fields.Selection(
        selection=[
            ('read', 'Read Only'),
            ('write', 'Read & Write'),
        ],
        string='Scope',
        required=True,
        default='write',
    )

    rate_limit = fields.Integer(
        string='Rate Limit (req/min)',
        default=60,
        help='Maximum requests per minute. 0 = unlimited.',
    )

    active = fields.Boolean(
        string='Active',
        default=True,
    )

    last_used = fields.Datetime(
        string='Last Used',
        readonly=True,
    )

    create_date = fields.Datetime(
        string='Created',
        readonly=True,
    )

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    def init(self) -> None:
        """Create the backing SQL table and key-hash index for this _auto=False model."""
        self.env.cr.execute(
            SQL(
                """
            CREATE TABLE IF NOT EXISTS %s (
                id SERIAL PRIMARY KEY,
                name VARCHAR NOT NULL,
                key_hash VARCHAR(64) NOT NULL,
                key_prefix VARCHAR(8),
                user_id INTEGER NOT NULL REFERENCES res_users(id) ON DELETE CASCADE,
                scope VARCHAR DEFAULT 'write',
                rate_limit INTEGER DEFAULT 60,
                active BOOLEAN DEFAULT true,
                last_used TIMESTAMP WITHOUT TIME ZONE,
                create_date TIMESTAMP WITHOUT TIME ZONE DEFAULT (now() AT TIME ZONE 'UTC'),
                write_date TIMESTAMP WITHOUT TIME ZONE DEFAULT (now() AT TIME ZONE 'UTC'),
                create_uid INTEGER REFERENCES res_users(id) ON DELETE SET NULL,
                write_uid INTEGER REFERENCES res_users(id) ON DELETE SET NULL
            )
            """,
                SQL.identifier(self._table),
            ),
        )
        self.env.cr.execute(
            SQL(
                'CREATE INDEX IF NOT EXISTS %s ON %s (key_hash)',
                SQL.identifier(f'{self._table}_key_hash_idx'),
                SQL.identifier(self._table),
            ),
        )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @staticmethod
    def _hash_key(key: str) -> str:
        """Return the SHA-256 hex digest used to store and look up an API key."""
        return hashlib.sha256(key.encode()).hexdigest()

    def _check_rate_limit(self) -> bool:
        """Return whether this key is within its per-minute request budget.

        The bucket is keyed by database as well as key id: the rate limiter is a
        process-global singleton, so two databases served by the same Odoo
        process would otherwise share one window for the same key id.
        """
        return rate_limiter.check(
            (self.env.cr.dbname, self.id),
            self.rate_limit,
            60,
        )

    @api.model
    def _authenticate_user_condition(self) -> SQL:
        """Return the SQL predicate the key's owning user ``u`` must satisfy.

        Requires an active user, as core ``_check_apikey_credentials`` does;
        override it to accept keys of intentionally inactive service users.
        """
        return SQL('u.active = true')

    def _check_no_tool_running(self) -> None:
        """Refuse to let a running tool issue or alter the keys it is bound by."""
        if TOOL_RUNNING.get():
            raise AccessError(
                self.env._('MCP keys cannot be created or changed by an MCP tool')
            )

    # ----------------------------------------------------------
    # Functions
    # ----------------------------------------------------------

    @api.model
    def generate_playground_key(
        self,
        name: str | None = None,
        scope: str = 'write',
    ) -> dict[str, Any]:
        """Create a key for the current user and return it with the plaintext.

        :return: key metadata including the one-time ``plaintext`` value
        """
        rate_limit = int(
            self.env['ir.config_parameter']
            .sudo()
            .get_param(
                'muk_mcp.rate_limit_requests',
                60,
            ),
        )
        raw_key = secrets.token_urlsafe(32)
        record = self.sudo().create(
            {
                'name': name or 'Playground',
                'user_id': self.env.uid,
                'key_hash': self._hash_key(raw_key),
                'key_prefix': raw_key[:8],
                'scope': scope,
                'rate_limit': rate_limit,
            },
        )
        return {
            'id': record.id,
            'name': record.name,
            'key_prefix': record.key_prefix,
            'scope': record.scope,
            'rate_limit': record.rate_limit,
            'plaintext': raw_key,
        }

    @api.model
    def authenticate(self, token: str) -> MCPKey | None:
        """Resolve a bearer token to its active key and stamp its last use.

        The owner must satisfy :meth:`_authenticate_user_condition`; the stamp is
        written at most once a minute and skips a key another request is stamping.
        Return the matching key, or ``None`` when no eligible key matches.
        """
        self.env['res.users'].flush_model(['active'])
        self.flush_model(['key_hash', 'active', 'user_id'])
        table = SQL.identifier(self._table)
        self.env.cr.execute(
            SQL(
                """
            SELECT k.id FROM %s k
            JOIN res_users u ON u.id = k.user_id
            WHERE k.key_hash = %s AND k.active = true AND %s
            LIMIT 1
            """,
                table,
                self._hash_key(token),
                self._authenticate_user_condition(),
            ),
        )
        row = self.env.cr.fetchone()
        if not row:
            return None
        try:
            with mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                self.env.cr.execute(
                    SQL(
                        "UPDATE %(table)s SET last_used = NOW() AT TIME ZONE 'UTC' "
                        'WHERE id IN (SELECT id FROM %(table)s WHERE id = %(id)s '
                        'AND (last_used IS NULL OR last_used < '
                        "NOW() AT TIME ZONE 'UTC' - INTERVAL '1 minute') "
                        'FOR NO KEY UPDATE SKIP LOCKED)',
                        table=table,
                        id=row[0],
                    ),
                )
        except psycopg2.Error:
            pass
        return self.sudo().browse(row[0])

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list: list[dict[str, Any]]) -> MCPKey:
        """Refuse a key issued from within a running tool."""
        self._check_no_tool_running()
        return super().create(vals_list)

    def write(self, vals: dict[str, Any]) -> bool:
        """Refuse a running tool, and an owner under whom the writer loses access."""
        self._check_no_tool_running()
        result = super().write(vals)
        if 'user_id' in vals:
            self.check_access('write')
        return result
