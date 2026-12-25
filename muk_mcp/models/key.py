import hashlib
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import SQL
from odoo.tools.misc import mute_logger

from odoo.addons.muk_mcp.tools.common import TOOL_RUNNING
from odoo.addons.muk_mcp.tools.rate_limit import rate_limiter


class MCPKey(models.Model):

    _name = 'muk_mcp.key'
    _description = "MCP API Key"
    _allow_sudo_commands = False
    _auto = False

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    name = fields.Char(
        string="Label",
        required=True,
    )

    key_hash = fields.Char(
        string="Key Hash",
        readonly=True,
        index=True,
    )

    key_prefix = fields.Char(
        string="Key Prefix",
        readonly=True,
        help="First 8 characters of the key for identification.",
    )

    user_id = fields.Many2one(
        comodel_name='res.users',
        string="User",
        required=True,
        default=lambda self: self.env.user,
        index=True,
        ondelete='cascade',
    )

    scope = fields.Selection(
        selection=[
            ('read', "Read Only"),
            ('write', "Read & Write"),
        ],
        string="Scope",
        required=True,
        default='write',
    )

    rate_limit = fields.Integer(
        string="Rate Limit (req/min)",
        default=60,
        help="Maximum requests per minute. 0 = unlimited.",
    )

    active = fields.Boolean(
        string="Active",
        default=True,
    )

    last_used = fields.Datetime(
        string="Last Used",
        readonly=True,
    )

    create_date = fields.Datetime(
        string="Created",
        readonly=True,
    )

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    def init(self):
        self.env.cr.execute(SQL(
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
        ))
        self.env.cr.execute(SQL(
            "CREATE INDEX IF NOT EXISTS %s ON %s (key_hash)",
            SQL.identifier(f'{self._table}_key_hash_idx'),
            SQL.identifier(self._table),
        ))

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @staticmethod
    def _hash_key(key):
        return hashlib.sha256(key.encode()).hexdigest()

    def _check_rate_limit(self):
        return rate_limiter.check(
            self.id, self.rate_limit, 60,
        )

    def _check_no_tool_running(self):
        """Refuse to let a running tool issue or alter the keys it is bound by."""
        if TOOL_RUNNING.get():
            raise AccessError(
                _("MCP keys cannot be created or changed by an MCP tool")
            )

    # ----------------------------------------------------------
    # Functions
    # ----------------------------------------------------------

    @api.model
    def generate_playground_key(self, name=None, scope='write'):
        rate_limit = int(self.env['ir.config_parameter'].sudo().get_param(
            'muk_mcp.rate_limit_requests', 60,
        ))
        raw_key = secrets.token_urlsafe(32)
        record = self.sudo().create({
            'name': name or 'Playground',
            'user_id': self.env.uid,
            'key_hash': self._hash_key(raw_key),
            'key_prefix': raw_key[:8],
            'scope': scope,
            'rate_limit': rate_limit,
        })
        return {
            'id': record.id,
            'name': record.name,
            'key_prefix': record.key_prefix,
            'scope': record.scope,
            'rate_limit': record.rate_limit,
            'plaintext': raw_key,
        }

    @api.model
    def authenticate(self, token):
        table = SQL.identifier(self._table)
        self.env.cr.execute(SQL(
            """
            SELECT id FROM %s
            WHERE key_hash = %s AND active = true
            LIMIT 1
            """,
            table,
            self._hash_key(token),
        ))
        row = self.env.cr.fetchone()
        if not row:
            return None
        try:
            with mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                self.env.cr.execute(SQL(
                    """
                    UPDATE %(table)s
                    SET last_used = NOW() AT TIME ZONE 'UTC'
                    WHERE id IN (
                        SELECT id FROM %(table)s
                        WHERE id = %(id)s AND (
                            last_used IS NULL OR
                            last_used < NOW() AT TIME ZONE 'UTC' - INTERVAL '1 minute'
                        )
                        FOR NO KEY UPDATE SKIP LOCKED
                    )
                    """,
                    table=table,
                    id=row[0],
                ))
        except Exception:
            pass
        return self.sudo().browse(row[0])

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        """Refuse a key issued from within a running tool."""
        self._check_no_tool_running()
        return super().create(vals_list)

    def write(self, vals):
        self._check_no_tool_running()
        result = super().write(vals)
        if 'user_id' in vals:
            self.check_access_rule('write')
        return result
