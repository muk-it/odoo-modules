from __future__ import annotations

from odoo.sql_db import Cursor

ADDED_MODELS = [
    ('provider_openai', 'chat', 'model_gpt_6_3_astra', 'gpt-6.3-astra'),
    ('provider_openai', 'chat', 'model_gpt_6_2_astra', 'gpt-6.2-astra'),
    ('provider_openai', 'chat', 'model_gpt_6_2_sol', 'gpt-6.2-sol'),
    ('provider_openai', 'chat', 'model_gpt_6_1_terra', 'gpt-6.1-terra'),
    ('provider_openai', 'chat', 'model_gpt_6_luna', 'gpt-6-luna'),
    ('provider_openai', 'image', 'model_gpt_image_2_6_flare', 'gpt-image-2.6-flare'),
    (
        'provider_openai',
        'image',
        'model_gpt_image_2_6_sunburst',
        'gpt-image-2.6-sunburst',
    ),
    ('provider_anthropic', 'chat', 'model_claude_fable_5_2', 'claude-fable-5-2'),
    ('provider_anthropic', 'chat', 'model_claude_opus_5_6', 'claude-opus-5-6'),
    ('provider_anthropic', 'chat', 'model_claude_opus_5_5', 'claude-opus-5-5'),
    ('provider_anthropic', 'chat', 'model_claude_sonnet_5_6', 'claude-sonnet-5-6'),
    ('provider_anthropic', 'chat', 'model_claude_sonnet_5_5', 'claude-sonnet-5-5'),
    ('provider_anthropic', 'chat', 'model_claude_haiku_5_5', 'claude-haiku-5-5'),
    ('provider_google', 'chat', 'model_gemini_helium', 'gemini-helium'),
    ('provider_google', 'chat', 'model_gemini_4_hydrogen', 'gemini-4-hydrogen'),
    ('provider_google', 'chat', 'model_gemini_4_neon', 'gemini-4-neon'),
    ('provider_google', 'chat', 'model_gemini_4_carbon', 'gemini-4-carbon'),
    ('provider_google', 'chat', 'model_gemini_3_6_flash', 'gemini-3.6-flash'),
    (
        'provider_google',
        'chat',
        'model_gemini_3_1_pro_preview',
        'gemini-3.1-pro-preview',
    ),
    ('provider_google', 'image', 'model_gemini_nano_banana_3', 'gemini-nano-banana-3'),
    (
        'provider_google',
        'image',
        'model_gemini_nano_banana_2_1',
        'gemini-nano-banana-2.1',
    ),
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
            SELECT 'muk_ai', %(xml_id)s, 'muk_ai.model', model.id, TRUE
              FROM muk_ai_model AS model
              JOIN ir_model_data AS provider
                ON provider.module = 'muk_ai'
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
