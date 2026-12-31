from __future__ import annotations

from odoo import Command, models
from odoo.tests import new_test_user

from odoo.addons.muk_ai.tests.common import AITestCommon


class EnterpriseAICommon(AITestCommon):
    """Serve Odoo AI with a priced chat and image model, and an agent with a tool."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        """Create the models, the user, and an agent with one tool."""
        super().setUpClass()
        cls.env['muk_ai.usage'].search([]).unlink()
        cls.model = cls._create_model(cls, 'test-chat')
        cls.image_model = cls._create_model(cls, 'test-image', 'image')
        cls.provider.write(
            {
                'default_chat_model_id': cls.model.id,
                'default_image_model_id': cls.image_model.id,
            }
        )
        cls.user = new_test_user(cls.env, 'odoo_ai_user')
        cls.tool = cls.env['ir.actions.server'].create(
            {
                'name': 'Greet',
                'model_id': cls.env['ir.model']._get_id('res.partner'),
                'state': 'code',
                'use_in_ai': True,
                'ai_tool_name': 'test_greet',
                'code': "ai['result'] = 'hello ' + name",
                'ai_tool_schema': (
                    '{"type": "object", "properties": {"name": {"type": "string"}},'
                    ' "required": ["name"]}'
                ),
            }
        )
        skill = cls.env['ai.skill'].create(
            {'name': 'Greeting', 'tool_ids': [Command.set(cls.tool.ids)]}
        )
        cls.agent = cls.env['ai.agent'].create(
            {'name': 'Greeter', 'skill_ids': [Command.set(skill.ids)]}
        )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _charges(self) -> models.BaseModel:
        """Return the charges booked on the AI features of Odoo Enterprise."""
        self.env.flush_all()
        return self.env['muk_ai.usage'].search([('purpose', '=', 'odoo_ai')])
