from __future__ import annotations

from odoo.sql_db import Cursor

SUCCESSORS = [
    {
        'old_id': 'model_gpt_5_6_luna_decision',
        'xml_id': 'model_gpt_6_luna_decision',
        'name': 'GPT-6 Luna',
        'technical_name': 'gpt-6-luna',
    },
    {
        'old_id': 'model_claude_haiku_4_5_decision',
        'xml_id': 'model_claude_haiku_5_5_decision',
        'name': 'Claude Haiku 5.5',
        'technical_name': 'claude-haiku-5-5',
    },
]


def migrate(cr: Cursor, version: str | None) -> None:
    """Carry the shipped decision models over to the current small models.

    Defaults and decisions on a record follow it to the successor, which the
    noupdate catalogue would otherwise ship as a second record. A successor
    the provider already has is left alone, and so is the retired model.
    """
    for successor in SUCCESSORS:
        cr.execute(
            """
            UPDATE muk_ai_model AS model
               SET name = %(name)s,
                   technical_name = %(technical_name)s,
                   input_rate = 0.1,
                   output_rate = 0.5
             WHERE id = (
                    SELECT res_id
                      FROM ir_model_data
                     WHERE module = 'muk_ai_decision' AND name = %(old_id)s
                   )
               AND NOT EXISTS (
                    SELECT 1
                      FROM muk_ai_model AS taken
                     WHERE taken.provider_id = model.provider_id
                       AND taken.technical_name = %(technical_name)s
                       AND taken.modality = model.modality
                   )
            """,
            successor,
        )
        cr.execute(
            """
            UPDATE ir_model_data
               SET name = %(xml_id)s
             WHERE module = 'muk_ai_decision' AND name = %(old_id)s
               AND res_id IN (
                    SELECT id
                      FROM muk_ai_model
                     WHERE technical_name = %(technical_name)s
                   )
            """,
            successor,
        )
