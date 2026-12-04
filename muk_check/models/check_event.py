from __future__ import annotations

from collections.abc import Callable

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError
from odoo.http import request


class CheckEvent(models.Model):
    """One security event that nobody can change or delete through Odoo."""

    _name = 'muk_check.event'
    _description = 'Security Event'
    _explanation = (
        'A log of who switched to superuser mode and who got or lost '
        'administrator rights, with the address and the browser.'
    )
    _rec_name = 'type'
    _order = 'id desc'

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def SESSION_KEY(self) -> str:
        """Return the session key holding the user who became the superuser."""
        return 'muk_check_superuser_uid'

    @property
    def ADMIN_GROUPS(self) -> tuple[str, ...]:
        """Return the administrator groups from the weakest to the strongest."""
        return ('base.group_erp_manager', 'base.group_system')

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    type = fields.Selection(
        selection=[
            ('superuser', 'Superuser Mode'),
            ('admin_granted', 'Administrator Granted'),
            ('admin_removed', 'Administrator Removed'),
        ],
        string='Event',
        readonly=True,
        required=True,
    )

    user_id = fields.Many2one(
        comodel_name='res.users',
        string='Done By',
        help='The person behind the change, also while in superuser mode.',
        readonly=True,
        index=True,
        ondelete='set null',
    )

    target_user_id = fields.Many2one(
        comodel_name='res.users',
        string='User',
        readonly=True,
        index=True,
        ondelete='set null',
    )

    group_id = fields.Many2one(
        comodel_name='res.groups',
        string='Group',
        readonly=True,
        ondelete='set null',
    )

    ip_address = fields.Char(
        string='IP Address',
        readonly=True,
    )

    user_agent = fields.Char(
        string='Browser',
        readonly=True,
    )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _acting_user_id(self) -> int:
        """Return the user behind the request, also while in superuser mode."""
        if self.env.uid == SUPERUSER_ID and request:
            return request.session.get(self.SESSION_KEY) or SUPERUSER_ID
        return self.env.uid

    def _record(self, vals_list: list[dict]) -> CheckEvent:
        """Create events with the acting user, the address and the browser."""
        context = {'user_id': self._acting_user_id()}
        if request:
            context['ip_address'] = request.httprequest.remote_addr
            context['user_agent'] = request.httprequest.user_agent.string
        return self.sudo().create([{**context, **vals} for vals in vals_list])

    def _admin_levels(self) -> dict[int, int]:
        """Map each administrator to the index of their strongest group plus one."""
        levels = {}
        for level, xmlid in enumerate(self.ADMIN_GROUPS, start=1):
            domain = [('all_group_ids', 'in', self.env.ref(xmlid).id)]
            users = (
                self.env['res.users']
                .sudo()
                .with_context(active_test=False)
                .search(domain)
            )
            levels.update(dict.fromkeys(users.ids, level))
        return levels

    def _track_admin_changes(
        self, change: Callable[..., models.BaseModel | bool], *args
    ) -> models.BaseModel | bool:
        """Run the change and record each user whose administrator group it changed."""
        before = self._admin_levels()
        result = change(*args)
        after = self._admin_levels()
        vals_list = []
        for user_id in sorted(before.keys() | after.keys()):
            old, new = before.get(user_id, 0), after.get(user_id, 0)
            if old != new:
                vals_list.append(
                    {
                        'type': 'admin_granted' if new > old else 'admin_removed',
                        'target_user_id': user_id,
                        'group_id': self.env.ref(
                            self.ADMIN_GROUPS[max(old, new) - 1]
                        ).id,
                    }
                )
        if vals_list:
            self._record(vals_list)
        return result

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    def write(self, vals: dict) -> bool:
        """Refuse every change, the log is append-only."""
        raise UserError(self.env._('Security events cannot be changed.'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_security_event(self) -> None:
        """Refuse every deletion, the log is append-only."""
        raise UserError(self.env._('Security events cannot be deleted.'))
