from __future__ import annotations

from odoo import api, fields, models


class MCPModelSelectionWizard(models.TransientModel):
    """Wizard to bulk-add models to the MCP access allowlist."""

    _name = 'muk_mcp_access.model.selection'
    _description = 'MCP Model Selection Wizard'
    _explanation = (
        'A wizard that adds several models to the MCP model allowlist at '
        'once, with the same permissions for each.'
    )

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    _existing_model_ids = fields.Many2many(
        comodel_name='ir.model',
        compute='_compute_existing_model_ids',
    )

    model_ids = fields.Many2many(
        comodel_name='ir.model',
        string='Models',
        required=True,
        domain="[('transient', '=', False), ('id', 'not in', _existing_model_ids)]",
    )

    allow_read = fields.Boolean(
        string='Read',
        default=True,
    )

    allow_write = fields.Boolean(
        string='Write',
        default=False,
    )

    allow_call = fields.Boolean(
        string='Methods',
        default=False,
    )

    # ----------------------------------------------------------
    # Actions
    # ----------------------------------------------------------

    def action_enable_models(self) -> dict:
        """Create allowlist entries for the selected models, skipping duplicates."""
        access_model = self.env['muk_mcp_access.model']
        existing = set(access_model.search([]).mapped('model_id').ids)
        vals_list = [
            {
                'model_id': model.id,
                'allow_read': self.allow_read,
                'allow_write': self.allow_write,
                'allow_call': self.allow_call,
            }
            for model in self.model_ids
            if model.id not in existing
        ]
        access_model.create(vals_list)
        return {'type': 'ir.actions.act_window_close'}

    # ----------------------------------------------------------
    # Compute
    # ----------------------------------------------------------

    @api.depends_context('uid')
    def _compute_existing_model_ids(self) -> None:
        """Compute the models already present in the allowlist for exclusion."""
        existing = self.env['muk_mcp_access.model'].search([])
        ids = existing.mapped('model_id').ids
        for record in self:
            record._existing_model_ids = ids
