from odoo.tests import TransactionCase


class TestIrModel(TransactionCase):
    """Cover the list view action on the model form."""

    def test_action_open_list_view_targets_the_model(self):
        action = self.env['ir.model']._get('res.partner').action_open_list_view()
        self.assertEqual(action['res_model'], 'res.partner')
        self.assertEqual(action['views'][0], (False, 'list'))
