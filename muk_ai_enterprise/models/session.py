from __future__ import annotations

import time

from odoo import api, models
from odoo.http import request


class MukAISession(models.Model):
    """Let the workers of the chats run the rounds of Odoo AI too."""

    _inherit = 'muk_ai.session'

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def ODOO_AI_ID(self) -> int:
        """Return the id the rounds of Odoo AI are queued under, as no chat has it."""
        return 0

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @api.model
    def _slice_end(self) -> float:
        """Return the monotonic time at which a worker slice begun now ends."""
        return time.monotonic() + self._slice_wallclock_seconds()

    @api.model
    def _dispatch_odoo_ai(self) -> None:
        """Have a worker run the rounds: a cron, and the request once it answered."""
        self._wake_worker_cron()
        if request and self._dispatch_inline():
            queued = getattr(request, 'muk_ai_dispatch_ids', ())
            request.muk_ai_dispatch_ids = tuple({*queued, self.ODOO_AI_ID})

    @api.model
    def _process_session_in_worker(self, session_id: int) -> bool:
        """Run the pending rounds of Odoo AI under the id they are queued under."""
        if session_id == self.ODOO_AI_ID:
            return self.env['ai.session']._run_pending_rounds(self._slice_end())
        return super()._process_session_in_worker(session_id)

    # ----------------------------------------------------------
    # Cron
    # ----------------------------------------------------------

    @api.model
    def _cron_run_pending_sessions(self) -> None:
        """Run the pending rounds of Odoo AI in the time the pending turns leave."""
        stop_at = self._slice_end()
        super()._cron_run_pending_sessions()
        self.env['ai.session']._run_pending_rounds(stop_at)
