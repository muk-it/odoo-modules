from __future__ import annotations

from odoo import SUPERUSER_ID, api
from odoo.sql_db import Cursor


def migrate(cr: Cursor, version: str) -> None:
    """Drop Codestral, which Mistral retires without a successor.

    A provider defaulting to it moves to Mistral Large 4; agents on it fall
    back to the default.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    codestral = env.ref('muk_ai_mistral.model_codestral', raise_if_not_found=False)
    if not codestral:
        return
    provider = env.ref('muk_ai_mistral.provider_mistral', raise_if_not_found=False)
    large = env.ref('muk_ai_mistral.model_mistral_large', raise_if_not_found=False)
    if provider and large and provider.default_chat_model_id == codestral:
        provider.default_chat_model_id = large
    codestral.unlink()
