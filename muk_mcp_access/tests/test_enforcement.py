from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

from odoo import models
from odoo.exceptions import AccessError
from odoo.tests import common, tagged

from odoo.addons.muk_mcp.core.registry import invalidate_registry_cache
from odoo.addons.muk_mcp.core.tool import mcp_tool


@mcp_tool(
    name='mcp_access_nested_write',
    description='Re-enter a read tool from inside a write tool.',
    input_schema={
        'type': 'object',
        'properties': {'model': {'type': 'string'}},
        'required': ['model'],
    },
    category='write',
)
def _nested_write_tool(self, model: str) -> dict[str, Any]:
    """Call a read tool, then resolve a model under the outer write category."""
    self.env['muk_mcp.tool']._call('list_models', {'limit': 1}, self.env)
    self._resolve_model(model)
    return {'resolved': model}


@tagged('post_install', '-at_install')
class TestMCPAccessEnforcement(common.TransactionCase):
    """Cover the tool-category enforcement path from ``_call`` to ``_resolve_model``."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        """Resolve the models and register the nested write probe tool."""
        super().setUpClass()
        cls.access_model = cls.env['muk_mcp_access.model']
        cls.tool_model = cls.env['muk_mcp.tool']
        cls.mixin = cls.env['muk_mcp.mixin']
        cls.mixin_cls = type(cls.env['muk_mcp.mixin'])
        cls.mixin_cls._mcp_access_nested_write = _nested_write_tool
        invalidate_registry_cache(cls.env)
        cls.addClassCleanup(invalidate_registry_cache, cls.env)
        cls.addClassCleanup(delattr, cls.mixin_cls, '_mcp_access_nested_write')

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _allow(
        self,
        model_name: str,
        *,
        read: bool = True,
        write: bool = False,
    ) -> None:
        """Add an allowlist entry for a model with the given permissions."""
        self.access_model.create(
            {
                'model_id': self.env['ir.model']._get_id(model_name),
                'allow_read': read,
                'allow_write': write,
            }
        )

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Invoke an MCP tool the way a cron or direct ORM caller does.

        No HTTP request is bound, which is exactly the situation in which the
        write restriction used to be skipped.
        """
        text, _info = self.tool_model._call(name, arguments, self.env)
        return json.loads(text) if isinstance(text, str) else text

    def _new_partner(self, name: str) -> models.BaseModel:
        """Create a plain partner to act on through the write tools."""
        return self.env['res.partner'].create({'name': name})

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_create_records_denied_on_read_only_model_without_request(self):
        self._allow('res.partner', read=True, write=False)
        with self.assertRaises(AccessError):
            self._call_tool(
                'create_records',
                {'model': 'res.partner', 'values': {'name': 'MCP_NO_REQUEST'}},
            )
        self.assertFalse(
            self.env['res.partner'].search([('name', '=', 'MCP_NO_REQUEST')]),
        )

    def test_create_records_allowed_on_write_model_without_request(self):
        self._allow('res.partner', read=True, write=True)
        result = self._call_tool(
            'create_records',
            {'model': 'res.partner', 'values': {'name': 'MCP_WRITE_OK'}},
        )
        self.assertTrue(result['id'])

    def test_update_records_denied_on_read_only_model_without_request(self):
        self._allow('res.partner', read=True, write=False)
        partner = self._new_partner('MCP_UPDATE_DENIED')
        with self.assertRaises(AccessError):
            self._call_tool(
                'update_records',
                {
                    'model': 'res.partner',
                    'ids': [partner.id],
                    'values': {'function': 'changed'},
                },
            )
        self.assertFalse(partner.function)

    def test_update_records_allowed_on_write_model_without_request(self):
        self._allow('res.partner', read=True, write=True)
        partner = self._new_partner('MCP_UPDATE_OK')
        self._call_tool(
            'update_records',
            {
                'model': 'res.partner',
                'ids': [partner.id],
                'values': {'function': 'changed'},
            },
        )
        self.assertEqual(partner.function, 'changed')

    def test_delete_records_denied_on_read_only_model_without_request(self):
        self._allow('res.partner', read=True, write=False)
        partner = self._new_partner('MCP_DELETE_DENIED')
        with self.assertRaises(AccessError):
            self._call_tool(
                'delete_records',
                {'model': 'res.partner', 'ids': [partner.id]},
            )
        self.assertTrue(partner.exists())

    def test_delete_records_allowed_on_write_model_without_request(self):
        self._allow('res.partner', read=True, write=True)
        partner = self._new_partner('MCP_DELETE_OK')
        self._call_tool(
            'delete_records',
            {'model': 'res.partner', 'ids': [partner.id]},
        )
        self.assertFalse(partner.exists())

    def test_call_method_denied_on_read_only_model_without_request(self):
        self._allow('res.partner', read=True, write=False)
        partner = self._new_partner('MCP_CALL_DENIED')
        with self.assertRaises(AccessError):
            self._call_tool(
                'call_method',
                {
                    'model': 'res.partner',
                    'method': 'write',
                    'ids': [partner.id],
                    'args': '[{"function": "changed"}]',
                },
            )
        self.assertFalse(partner.function)

    def test_call_method_allowed_on_write_model_without_request(self):
        self._allow('res.partner', read=True, write=True)
        partner = self._new_partner('MCP_CALL_OK')
        self._call_tool(
            'call_method',
            {
                'model': 'res.partner',
                'method': 'write',
                'ids': [partner.id],
                'args': '[{"function": "changed"}]',
            },
        )
        self.assertEqual(partner.function, 'changed')

    def test_nested_read_tool_does_not_downgrade_outer_write_tool(self):
        self._allow('res.partner', read=True, write=False)
        with self.assertRaises(AccessError):
            self._call_tool(
                'mcp_access_nested_write',
                {'model': 'res.partner'},
            )

    def test_nested_read_tool_keeps_outer_write_tool_working(self):
        self._allow('res.partner', read=True, write=True)
        result = self._call_tool(
            'mcp_access_nested_write',
            {'model': 'res.partner'},
        )
        self.assertEqual(result, {'resolved': 'res.partner'})

    def test_context_override_cannot_downgrade_write_tool(self):
        self._allow('res.partner', read=True, write=False)
        with self.assertRaises(AccessError):
            self._call_tool(
                'create_records',
                {
                    'model': 'res.partner',
                    'values': {'name': 'MCP_CONTEXT_DOWNGRADE'},
                    'context': {'mcp_tool_category': 'read'},
                },
            )
        self.assertFalse(
            self.env['res.partner'].search(
                [('name', '=', 'MCP_CONTEXT_DOWNGRADE')],
            ),
        )

    def test_context_override_is_still_applied_to_the_tool(self):
        self._allow('res.partner', read=True, write=True)
        result = self._call_tool(
            'create_records',
            {
                'model': 'res.partner',
                'values': {'name': 'MCP_CONTEXT_KEPT'},
                'context': {'default_function': 'from_context'},
            },
        )
        self.assertEqual(
            self.env['res.partner'].browse(result['id']).function,
            'from_context',
        )

    def test_write_only_entry_denies_read_tool_and_allows_write_tool(self):
        self._allow('res.partner', read=False, write=True)
        with self.assertRaises(AccessError):
            self._call_tool(
                'search_read',
                {'model': 'res.partner', 'fields': ['name']},
            )
        result = self._call_tool(
            'create_records',
            {'model': 'res.partner', 'values': {'name': 'MCP_WRITE_ONLY'}},
        )
        self.assertTrue(result['id'])

    def test_read_only_entry_allows_read_tool_and_denies_write_tool(self):
        self._allow('res.partner', read=True, write=False)
        rows = self._call_tool(
            'search_read',
            {'model': 'res.partner', 'fields': ['name'], 'limit': 1},
        )
        self.assertIsInstance(rows, list)
        with self.assertRaises(AccessError):
            self._call_tool(
                'create_records',
                {'model': 'res.partner', 'values': {'name': 'MCP_READ_ONLY'}},
            )

    def test_unlisted_model_denied_for_sudo_and_admin(self):
        self._allow('res.partner')
        admin = self.env.ref('base.user_admin')
        with self.assertRaises(AccessError):
            self.mixin.sudo()._resolve_model('res.country')
        with self.assertRaises(AccessError):
            self.mixin.with_user(admin)._resolve_model('res.country')

    def test_archiving_every_entry_reopens_the_whole_registry(self):
        entry = self.access_model.create(
            {
                'model_id': self.env['ir.model']._get_id('res.partner'),
                'allow_read': True,
            }
        )
        self.assertTrue(self.access_model._is_active())
        with self.assertRaises(AccessError):
            self.mixin._resolve_model('res.country')
        entry.active = False
        self.assertFalse(self.access_model._is_active())
        self.assertEqual(
            self.mixin._resolve_model('res.country')._name,
            'res.country',
        )

    def test_deleting_every_entry_reopens_the_whole_registry(self):
        entry = self.access_model.create(
            {
                'model_id': self.env['ir.model']._get_id('res.partner'),
                'allow_read': True,
            }
        )
        with self.assertRaises(AccessError):
            self.mixin._resolve_model('res.country')
        entry.unlink()
        self.assertFalse(self.access_model._is_active())
        self.assertEqual(
            self.mixin._resolve_model('res.country')._name,
            'res.country',
        )

    def test_a_call_cannot_reach_an_unlisted_model(self):
        self._allow('res.partner', write=True)
        closed = [['code', '=', 'AT']]
        nested = [['country_id.code', '=', 'AT']]
        defaults = {'default_category_id': [[0, 0, {'name': 'MCP_X'}]]}
        colors = {'field': 'country_id.code', 'colors': {'AT': 'success'}}
        calls = (
            ('search_count', {'domain': [['country_id', 'any', closed]]}),
            ('search_count', {'domain': [['country_id', 'ANY', closed]]}),
            ('search_count', {'domain': [['parent_id', 'not any', nested]]}),
            ('read_group', {'groupby': ['country_id.code']}),
            ('create_records', {'values': {'name': 'MCP_X'}, 'context': defaults}),
            ('call_method', {'method': 'search_count', 'args': [nested]}),
            ('call_method', {'method': 'search_read', 'kwargs': {'domain': nested}}),
            ('call_method', {'method': 'name_search', 'kwargs': {'domain': nested}}),
            (
                'call_method',
                {
                    'method': 'load',
                    'args': [['name', 'category_id/name'], [['MCP_X', 'MCP_X']]],
                },
            ),
            (
                'call_method',
                {
                    'method': 'create',
                    'args': '[{"name": "MCP_X", "category_id": [(0, 0, {"name": "X"})]}]',
                },
            ),
            (
                'call_method',
                {
                    'method': 'create',
                    'args': [{'name': 'MCP_X'}],
                    'kwargs': {'context': defaults},
                },
            ),
            (
                'call_method',
                {
                    'method': 'search_panel_select_range',
                    'args': ['parent_id'],
                    'kwargs': {'comodel_domain': nested},
                },
            ),
            (
                'call_method',
                {
                    'method': 'formatted_read_group',
                    'args': [[]],
                    'kwargs': {'groupby': ['country_id.code']},
                },
            ),
            (
                'call_method',
                {
                    'method': 'formatted_read_grouping_sets',
                    'args': [[]],
                    'kwargs': {'grouping_sets': [['country_id.code']]},
                },
            ),
            (
                'call_method',
                {
                    'method': 'read_progress_bar',
                    'args': [[]],
                    'kwargs': {'group_by': 'name', 'progress_bar': colors},
                },
            ),
        )
        for name, arguments in calls:
            with self.subTest(tool=name, **arguments), self.assertRaises(AccessError):
                self._call_tool(name, {'model': 'res.partner', **arguments})

    def test_an_allowlist_closes_only_the_methods_it_cannot_check(self):
        partner = self._new_partner('MCP_TARGET')
        call = {'model': 'res.partner', 'ids': partner.ids}
        blocked = (
            {**call, 'method': 'copy_data'},
            {**call, 'method': 'export_data', 'args': [['name']]},
        )
        for arguments in blocked:
            self.assertTrue(self._call_tool('call_method', arguments))
        self._allow('res.partner', write=True)
        for arguments in blocked:
            with self.subTest(**arguments), self.assertRaises(AccessError):
                self._call_tool('call_method', arguments)
        post = {**call, 'method': 'message_post', 'kwargs': {'body': 'MCP_POST'}}
        self.mixin._mcp_call_method(**post)
        self.assertIn('MCP_POST', partner.message_ids[0].body)
        metadata = self._call_tool('call_method', {**call, 'method': 'get_metadata'})
        self.assertEqual(metadata[0]['id'], partner.id)

    def test_a_read_only_model_runs_only_methods_that_cannot_write(self):
        partner = self._new_partner('MCP_TARGET')
        partner.country_id = self.env.ref('base.at')
        self._allow('res.partner')
        call = {'model': 'res.partner', 'ids': partner.ids}
        specification = {'name': {}, 'country_id': {'fields': {'code': {}}}}
        read = {**call, 'method': 'web_read', 'args': [specification]}
        row = self._call_tool('call_method', read)[0]
        self.assertEqual(row['name'], 'MCP_TARGET')
        self.assertNotIn('code', row['country_id'])
        with self.assertRaises(AccessError):
            self._call_tool('call_method', {**call, 'method': 'unlink'})

    def test_nested_fields_follow_the_read_permission(self):
        self._allow('res.partner', write=True)
        country = self.env.ref('base.at')
        partner = self._new_partner('MCP_TARGET')
        partner.country_id = country
        name = {'id': country.id, 'display_name': country.display_name}
        specification = {'country_id': {'fields': {'display_name': {}, 'code': {}}}}
        arguments = {'model': 'res.partner', 'method': 'web_read', 'ids': [partner.id]}
        arguments['kwargs'] = {'specification': specification}
        self.assertEqual(
            self._call_tool('call_method', arguments)[0]['country_id'], name
        )
        self._allow('res.country')
        self.assertEqual(
            self._call_tool('call_method', arguments)[0]['country_id'],
            {**name, 'code': 'AT'},
        )
        domain = [['country_id', 'any', [['code', '=', 'AT']]], ['id', '=', partner.id]]
        self.assertEqual(
            self._call_tool('search_count', {'model': 'res.partner', 'domain': domain}),
            {'count': 1},
        )

    def test_a_method_cannot_name_a_record_outside_the_domain(self):
        self._allow('res.partner', write=True)
        self.access_model.search([]).domain = "[('name', '!=', 'MCP_HIDDEN')]"
        partner = self._new_partner('MCP_TARGET')
        hidden = self._new_partner('MCP_HIDDEN')
        call = {'model': 'res.partner', 'method': 'move', 'ids': partner.ids}
        change = {'child_ids': [[1, hidden.id, {'function': 'changed'}]]}
        with patch.object(
            self.registry['res.partner'],
            'move',
            lambda records, record_id=None, values=None: True,
            create=True,
        ):
            for kwargs in ({'record_id': hidden.id}, {'values': {'1': change}}):
                with self.subTest(**kwargs), self.assertRaises(AccessError):
                    self._call_tool('call_method', {**call, 'kwargs': kwargs})
            allowed = {**call, 'kwargs': {'record_id': partner.id}}
            self.assertTrue(self._call_tool('call_method', allowed))

    def test_a_command_cannot_change_a_record_outside_the_domain(self):
        self._allow('res.partner', write=True)
        self.access_model.search([]).domain = "[('name', '!=', 'MCP_HIDDEN')]"
        partner = self._new_partner('MCP_TARGET')
        child = self._new_partner('MCP_HIDDEN')
        child.parent_id = partner
        values = {'child_ids': [[1, child.id, {'function': 'changed'}]]}
        with self.assertRaises(AccessError):
            self._call_tool(
                'update_records',
                {'model': 'res.partner', 'ids': partner.ids, 'values': values},
            )

    def test_a_related_record_outside_its_domain_stays_hidden(self):
        self._allow('res.partner', write=True)
        self._allow('res.country')
        entry = self.access_model.search([('model_name', '=', 'res.country')])
        parent = self._new_partner('MCP_PARENT')
        self.env['res.partner'].create(
            [
                {
                    'name': f'MCP_{code}',
                    'type': 'other',
                    'parent_id': parent.id,
                    'country_id': self.env.ref(f'base.{code.lower()}').id,
                }
                for code in ('AT', 'DE')
            ]
        )
        inner = [['name', 'like', 'MCP_']]
        path = 'country_id.code'
        conditions = (
            [path, '=', 'DE'],
            ['child_ids.country_id.code', '=', 'DE'],
            ['country_id', 'any', [['code', '=', 'DE']]],
        )
        calls = (
            ('export_records', {'fields': ['country_id/code']}),
            ('export_records', {'fields': ['child_ids/country_id/code']}),
            ('read_group', {'groupby': [path]}),
        )
        for hidden in (False, True):
            entry.domain = "[('code', '=', 'AT')]" if hidden else False
            for condition in conditions:
                with self.subTest(condition=condition, hidden=hidden):
                    result = self._call_tool(
                        'search_count',
                        {'model': 'res.partner', 'domain': [*inner, condition]},
                    )
                    self.assertEqual(bool(result['count']), not hidden)
            for name, arguments in calls:
                call = {'model': 'res.partner', 'domain': inner, **arguments}
                with self.subTest(tool=name, hidden=hidden, **arguments):
                    if hidden:
                        with self.assertRaises(AccessError):
                            self._call_tool(name, call)
                    else:
                        self.assertTrue(self._call_tool(name, call))
        visible = {'model': 'res.partner', 'domain': [['name', '=', 'MCP_AT']]}
        for name, arguments in (calls[0], *calls[2:]):
            with self.subTest(tool=name, visible=True, **arguments):
                self.assertTrue(self._call_tool(name, {**visible, **arguments}))

    def test_nested_fields_of_a_hidden_record_are_reduced_to_its_name(self):
        self._allow('res.partner', write=True)
        self._allow('res.country')
        entry = self.access_model.search([('model_name', '=', 'res.country')])
        entry.domain = "[('code', '=', 'AT')]"
        partner = self._new_partner('MCP_TARGET')
        fields = {'country_id': {'fields': {'display_name': {}, 'code': {}}}}
        lines = {'child_ids': {'fields': fields}}
        for xmlid, visible in (('base.at', True), ('base.de', False)):
            country = self.env.ref(xmlid)
            name = {'id': country.id, 'display_name': country.display_name}
            expected = {**name, 'code': country.code} if visible else name
            values = {'country_id': country.id}
            child = self._new_partner('MCP_CHILD')
            child.write({**values, 'parent_id': partner.id})
            domain = [['id', '=', child.id]]
            cases = (
                ('web_save', child, [values, fields], lambda r: r[0]),
                ('web_read', child, [fields], lambda r: r[0]),
                ('web_read', partner, [lines], lambda r: r[0]['child_ids'][0]),
                ('web_search_read', None, [domain, fields], lambda r: r['records'][0]),
                ('onchange', child, [values, ['country_id'], fields], None),
                ('onchange_batch', None, [[values], ['country_id'], fields], None),
            )
            for method, record, args, row in cases:
                call = {'model': 'res.partner', 'method': method, 'args': args}
                if record:
                    call['ids'] = record.ids
                with self.subTest(method=method, args=args, visible=visible):
                    result = self._call_tool('call_method', call)
                    if row:
                        self.assertEqual(row(result)['country_id'], expected)
                    elif not visible:
                        self.assertNotIn(f'"{country.code}"', json.dumps(result))
            child.unlink()
