from __future__ import annotations

from odoo import http
from odoo.http import Response, request

from odoo.addons.web.controllers import home


class Home(home.Home):
    """Record who switches to superuser mode."""

    # ----------------------------------------------------------
    # Routes
    # ----------------------------------------------------------

    @http.route(readonly=False)
    def switch_to_admin(self) -> Response:
        """Record the switch and keep the real user on the session, then switch."""
        user = request.env.user
        if user._is_system() and not user._is_superuser():
            request.env['muk_check.event']._record([{'type': 'superuser'}])
            request.session[request.env['muk_check.event'].SESSION_KEY] = user.id
        return super().switch_to_admin()
