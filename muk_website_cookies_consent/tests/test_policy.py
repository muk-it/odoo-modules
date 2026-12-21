from __future__ import annotations

from odoo.tests import TransactionCase, tagged

CORE_DO_NOT_TRACK = (
    'We do not currently support Do Not Track signals, as there is no industry '
    'standard for compliance.'
)
GERMAN_DO_NOT_TRACK = 'Wir unterstützen derzeit keine Do-Not-Track-Signale.'
EDITED_POLICY = (
    '<t t-name="website.cookie_policy"><t t-call="website.layout">'
    '<div id="wrap" class="oe_structure"><p>Our own legal text.</p></div>'
    '</t></t>'
)


@tagged('post_install', '-at_install')
class TestPolicy(TransactionCase):
    """The policy extension applies to every version of the policy page."""

    def test_the_signal_paragraph_is_replaced_in_a_translated_policy(self):
        self.env['res.lang']._activate_lang('de_DE')
        view = self.env.ref('website.cookie_policy')
        view.update_field_translations(
            'arch_db', {'de_DE': {CORE_DO_NOT_TRACK: GERMAN_DO_NOT_TRACK}}
        )
        for lang, core in (
            ('en_US', CORE_DO_NOT_TRACK),
            ('de_DE', GERMAN_DO_NOT_TRACK),
        ):
            arch = view.with_context(lang=lang)._get_combined_arch()
            self.assertTrue(arch.xpath("//p[@t-if='website.cookie_respect_gpc']"), lang)
            self.assertNotIn(core, arch.xpath('string(.)'), lang)

    def test_the_declaration_replaces_the_table_or_follows_an_edited_page(self):
        generic = self.env.ref('website.cookie_policy')
        website = self.env['website'].create({'name': 'Edited Policy'})
        generic.with_context(website_id=website.id).write({'arch': EDITED_POLICY})
        edited = self.env['ir.ui.view'].search(
            [('key', '=', generic.key), ('website_id', '=', website.id)]
        )
        for view, kept in (
            (generic, 'Cookie Policy'),
            (edited.with_context(website_id=website.id), 'Our own legal text.'),
        ):
            text = view._get_combined_arch().xpath('string(.)')
            self.assertIn(kept, text, kept)
            self.assertIn('Global Privacy Control', text, kept)
            self.assertNotIn('Category of Cookie', text, kept)
            self.assertEqual(text.count('This declaration reflects version'), 1, kept)
