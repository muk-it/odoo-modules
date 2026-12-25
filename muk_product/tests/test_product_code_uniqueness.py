from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase


class TestProductCodeUniqueness(TransactionCase):
    """Test that duplicate product references are refused with a usable error."""

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_reference_is_unique_among_active_products_of_a_company(self):
        products = self.env['product.product']
        company = self.env.company.id
        other = self.env['res.company'].create({'name': 'Uniq Company'}).id
        cases = [
            ('same company', {'company_id': company}, {'company_id': company}, True),
            ('shared product', {'company_id': False}, {'company_id': company}, True),
            ('other company', {'company_id': other}, {'company_id': company}, False),
            ('archived', {'active': False}, {}, False),
        ]
        for name, first, second, refused in cases:
            with self.subTest(name):
                products.create({'name': name, 'default_code': name, **first})
                product = products.create({'name': name, **second})
                if refused:
                    with self.assertRaises(ValidationError):
                        product.default_code = name
                else:
                    product.default_code = name

    def test_duplicates_from_module_data_do_not_disable_the_check(self):
        products = self.env['product.product']
        vals = {'name': 'Uniq Data', 'default_code': 'UNIQ-DATA'}
        products.with_context(install_mode=True).create([dict(vals), dict(vals)])
        with self.assertRaises(ValidationError):
            products.create(vals)

    def test_importing_a_duplicate_code_reports_a_usable_row_error(self):
        products = self.env['product.product']
        result = products.load(
            ['name', 'default_code'],
            [
                ['Uniq Import A', 'UNIQ-IMPORT-1'],
                ['Uniq Import B', 'UNIQ-IMPORT-1'],
                ['Uniq Import C', 'UNIQ-IMPORT-2'],
            ],
        )
        self.assertFalse(result['ids'])
        error = result['messages'][-1]
        self.assertEqual(error['rows'], {'from': 1, 'to': 1})
        self.assertEqual(
            error['message'],
            'Another product already uses the internal reference: UNIQ-IMPORT-1',
        )
        self.assertFalse(
            products.search_count(
                [('default_code', 'in', ['UNIQ-IMPORT-1', 'UNIQ-IMPORT-2'])]
            )
        )
