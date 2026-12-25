from __future__ import annotations

from odoo import SUPERUSER_ID, api
from odoo.sql_db import Cursor

FLASH_RATES = {
    'notes': 'Google bills half these rates through 2026-12-31.',
    'input_rate': 1.5,
    'output_rate': 7.5,
    'cache_read_rate': 0.15,
}

MODEL_UPDATES = {
    'model_gpt_5_6_sol': {
        'notes': False,
        'input_rate': 5.0,
        'output_rate': 30.0,
        'cache_read_rate': 0.5,
        'cache_write_rate': 6.25,
    },
    'model_gemini_4_carbon': {
        'notes': False,
        'input_rate': 4.0,
        'output_rate': 20.0,
        'cache_read_rate': 0.2,
    },
    'model_gemini_3_8_flash': FLASH_RATES,
    'model_gemini_3_6_flash': FLASH_RATES,
}

REMOVED_MODELS = [
    'model_gemini_4_argon',
    'model_gemini_3_1_flash_image',
]

SUPERSEDED_DEFAULTS = [
    (
        'provider_anthropic',
        'chat',
        'model_claude_sonnet_5_5',
        'model_claude_sonnet_5_6',
    ),
    ('provider_google', 'chat', 'model_gemini_4_hydrogen', 'model_gemini_helium'),
    (
        'provider_google',
        'image',
        'model_gemini_nano_banana_2_1',
        'model_gemini_nano_banana_3',
    ),
]


def migrate(cr: Cursor, version: str) -> None:
    """Sync the noupdate catalogue with the current provider line-ups.

    Refresh the survivors, move a provider default to the successor while it
    is unset, the shipped one or a model being dropped, then drop the models
    the vendors retire. Agents on a dropped model fall back to the default.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xml_id, values in MODEL_UPDATES.items():
        if record := env.ref(f'muk_ai.{xml_id}', raise_if_not_found=False):
            record.write(values)
    removed = env['muk_ai.model']
    for xml_id in REMOVED_MODELS:
        removed |= env.ref(f'muk_ai.{xml_id}', raise_if_not_found=False) or removed
    for provider_id, modality, shipped, current in SUPERSEDED_DEFAULTS:
        provider = env.ref(f'muk_ai.{provider_id}', raise_if_not_found=False)
        model = env.ref(f'muk_ai.{current}', raise_if_not_found=False)
        previous = env.ref(f'muk_ai.{shipped}', raise_if_not_found=False)
        if not (provider and model):
            continue
        default = provider[f'default_{modality}_model_id']
        if not default or default == previous or default in removed:
            provider[f'default_{modality}_model_id'] = model
    removed.unlink()
