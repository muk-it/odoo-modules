from __future__ import annotations

from odoo.sql_db import Cursor

ADDED_MODELS = [
    ('provider_mistral', 'chat', 'model_mistral_5_flash', 'mistral-5-flash'),
    ('provider_mistral', 'chat', 'model_mistral_5_nano', 'mistral-5-nano'),
    ('provider_mistral', 'chat', 'model_zai_glm_5_4', 'zai-glm-5-4'),
    ('provider_mistral', 'chat', 'model_zai_glm_flash', 'zai-glm-5-3-flash'),
    ('provider_mistral', 'chat', 'model_deepseek_flash', 'deepseek-v4-1-flash-1017'),
]


def migrate(cr: Cursor, version: str) -> None:
    """Link a model an administrator already added to the shipped external id.

    The noupdate catalogue then keeps that record, where creating the shipped
    one beside it breaks the unique key.
    """
    for provider, modality, xml_id, technical_name in ADDED_MODELS:
        cr.execute(
            """
            INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
            SELECT 'muk_ai_mistral', %(xml_id)s, 'muk_ai.model', model.id, TRUE
              FROM muk_ai_model AS model
              JOIN ir_model_data AS provider
                ON provider.module = 'muk_ai_mistral'
               AND provider.name = %(provider)s
               AND provider.res_id = model.provider_id
             WHERE model.technical_name = %(technical_name)s
               AND model.modality = %(modality)s
                ON CONFLICT (module, name) DO NOTHING
            """,
            {
                'provider': provider,
                'modality': modality,
                'xml_id': xml_id,
                'technical_name': technical_name,
            },
        )
