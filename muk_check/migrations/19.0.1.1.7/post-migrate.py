from __future__ import annotations

from odoo import SUPERUSER_ID, api
from odoo.sql_db import Cursor


def migrate(cr: Cursor, version: str | None) -> None:
    """Let the scheduled check skip a run while another check is running."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref('muk_check.ir_cron_check', raise_if_not_found=False)
    if cron:
        cron.code = 'model._cron_run()'
