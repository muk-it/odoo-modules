from __future__ import annotations

import inspect
import secrets
from collections.abc import Callable
from typing import Any

from odoo import api, models
from odoo.exceptions import AccessError
from odoo.fields import Domain

from odoo.addons.muk_mcp.tools.exception import MCPCapabilityRequired, MCPInputRequired
from odoo.addons.muk_mcp.tools.parser import coerce_json_value, normalize_ids


class MCPMixin(models.AbstractModel):
    """Enforce the access allowlist and record domains on MCP operations."""

    _inherit = 'muk_mcp.mixin'

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def MCP_CHECKED_METHODS(self) -> frozenset[str]:
        """Return the generic methods whose arguments an allowlist checks.

        Every other method all models share runs with the allowlist added to
        the access rights of the user.
        """
        return frozenset(
            {
                'action_archive',
                'action_unarchive',
                'copy',
                'create',
                'default_get',
                'fields_get',
                'get_gantt_data',
                'get_view',
                'get_views',
                'grid_unavailability',
                'hierarchy_read',
                'name_create',
                'onchange',
                'onchange_batch',
                'read',
                'search_read',
                'unlink',
                'web_gantt_reschedule',
                'web_name_search',
                'web_read',
                'web_read_group',
                'web_resequence',
                'web_save',
                'web_save_multi',
                'web_save_offline',
                'web_search_read',
                'web_unlink',
                'write',
            }
        )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @api.model
    def _resolve_model(self, model: str) -> models.BaseModel:
        """Resolve a model after asserting it is reachable for the current tool category.

        :raise AccessError: when the model is not exposed via MCP for the
            tool category carried in the context.
        """
        result = super()._resolve_model(model)
        category = self.env.context.get('mcp_tool_category') or 'read'
        if not self.env['muk_mcp_access.model']._is_model_allowed(
            model,
            category,
        ):
            raise AccessError(
                self.env._(
                    'Model %(model)r is not accessible via MCP.',
                    model=model,
                )
            )
        if category == 'write':
            self._mcp_assert_defaults_allowed(self.env.context)
            self._mcp_assert_confirmed(model)
        return result

    @api.model
    def _mcp_confirmation_names(self, model: str, target: Any, ids: Any) -> str:
        """Return the names of the records a question is about, ten at most."""
        if target != model or not ids:
            return ''
        domain = Domain('id', 'in', normalize_ids(ids))
        records = (
            self.env[model]
            .with_context(active_test=False)
            .search(domain & Domain(self._mcp_record_domain(model) or []), limit=10)
        )
        return ', '.join(records.mapped('display_name'))

    @api.model
    def _mcp_assert_confirmed(self, model: str) -> None:
        """Assert the user confirmed the running call if the model asks for it.

        :raise MCPInputRequired: when the client has to ask the user.
        :raise AccessError: when the user refused, or the client cannot ask.
        """
        elicitation = self.env.context.get('mcp_elicitation')
        if not elicitation or elicitation['answer'] == 'accept':
            return
        if not self.env['muk_mcp_access.model']._is_confirmation_needed(model):
            return
        name = self.env['ir.model']._get(model).name
        if elicitation['answer']:
            raise AccessError(
                self.env._('The user did not allow this change to %s.', name)
            )
        if not (elicitation['stateless'] and elicitation['supported']):
            message = self.env._(
                'Changes to %s need the confirmation of the user, and this client '
                'cannot ask for it.',
                name,
            )
            if elicitation['stateless']:
                raise MCPCapabilityRequired(message, {'elicitation': {'form': {}}})
            raise AccessError(message)
        question = self.env._('Allow this change to %s?', name)
        records = self._mcp_confirmation_names(model, *elicitation['target'])
        raise MCPInputRequired(
            question,
            {
                'confirm': {
                    'method': 'elicitation/create',
                    'params': {
                        'mode': 'form',
                        'message': '\n'.join(
                            filter(None, (question, records, elicitation['call']))
                        ),
                        'requestedSchema': {'type': 'object', 'properties': {}},
                    },
                },
            },
            secrets.token_urlsafe(32),
        )

    @api.model
    def _mcp_record_domain(self, model: str) -> list | None:
        """Return the configured record domain for a model, or ``None`` when unrestricted."""
        return self.env['muk_mcp_access.model']._get_model_domain(model)

    @api.model
    def _mcp_apply_domain(self, model: str, domain) -> list:
        """Combine the caller domain with the model's configured record domain.

        :raise AccessError: when a field path of the domain passes through a
            model that is not readable via MCP.
        """
        base = self._mcp_restrict_domain(model, domain)
        extra = self._mcp_record_domain(model)
        if extra is None:
            return base
        return list(Domain(base or []) & Domain(extra))

    @api.model
    def _mcp_restrict_domain(self, model: str, domain: Any) -> Any:
        """Return a domain that tests related records only where they are exposed.

        :raise AccessError: when a path passes through an unexposed model.
        """
        leaves = coerce_json_value(domain)
        if not isinstance(leaves, list | tuple):
            return domain
        return [
            self._mcp_restrict_leaf(model, leaf)
            if isinstance(leaf, list | tuple) and len(leaf) == 3
            else leaf
            for leaf in leaves
        ]

    @api.model
    def _mcp_restrict_leaf(self, model: str, leaf: list | tuple) -> list | tuple:
        """Merge the record domains of the related models into one condition."""
        name, _dot, rest = str(leaf[0]).partition('.')
        field = self.env[model]._fields.get(name)
        nested = leaf[1] in ('any', 'not any')
        if not field or not field.relational or not (rest or nested):
            return leaf
        reader = self.with_context(mcp_tool_category='read')
        comodel = reader._resolve_model(field.comodel_name)._name
        extra = self._mcp_record_domain(comodel)
        if rest:
            inner = [reader._mcp_restrict_leaf(comodel, [rest, *leaf[1:]])]
            if extra is None and inner == [[rest, *leaf[1:]]]:
                return leaf
        else:
            inner = reader._mcp_restrict_domain(comodel, leaf[2])
        operator = 'any' if rest else leaf[1]
        return [name, operator, list(Domain(inner) & Domain(extra or []))]

    @api.model
    def _mcp_assert_groups_allowed(self, model: str, specs: Any, domain: Any) -> None:
        """Assert every field path the matches of a domain are grouped by is readable.

        :raise AccessError: when a path reaches an unexposed model or record.
        """
        for spec in [specs] if isinstance(specs, str) else specs or []:
            if isinstance(spec, str):
                path = spec.split(':')[0].split('.')
                self._mcp_assert_path_allowed(model, path, domain or [])
            else:
                self._mcp_assert_groups_allowed(model, spec, domain)

    @api.model
    def _mcp_assert_defaults_allowed(self, context: dict[str, Any]) -> None:
        """Assert no default value of a context changes related records.

        :raise AccessError: when a default holds an x2many command that
            creates, updates or deletes records while an allowlist is active.
        """
        commands = [
            command
            for name, value in context.items()
            if name.startswith('default_') and isinstance(value, list | tuple)
            for command in value
            if isinstance(command, list | tuple) and command and command[0] in (0, 1, 2)
        ]
        if commands and self.env['muk_mcp_access.model']._is_active():
            raise AccessError(
                self.env._('Default values cannot change related records via MCP.')
            )

    @api.model
    def _mcp_restrict_specification(
        self,
        model: str | None,
        specification: dict[str, Any],
    ) -> dict[str, Any]:
        """Reduce the nested fields of an unexposed model to the record name."""
        access = self.env['muk_mcp_access.model']
        fields = self.env[model]._fields if model else {}
        result = {}
        for name, spec in specification.items():
            field = fields.get(name)
            comodel = getattr(field, 'comodel_name', None)
            if nested := spec and spec.get('fields'):
                if comodel and access._is_model_allowed(comodel, 'read'):
                    nested = self._mcp_restrict_specification(comodel, nested)
                elif field and field.type == 'properties':
                    nested = self._mcp_restrict_specification(None, nested)
                else:
                    nested = {
                        key: {} for key in nested if key in ('id', 'display_name')
                    }
                spec = {**spec, 'fields': nested}
            result[name] = spec
        return result

    @api.model
    def _mcp_restrict_rows(self, model: str, rows: list[dict[str, Any]]) -> None:
        """Reduce nested records outside their record domain to the record name."""
        for name, field in self.env[model]._fields.items():
            if not field.relational:
                continue
            values = [row[name] for row in rows if name in row]
            nested = []
            for value in values:
                for item in value if isinstance(value, list | tuple) else [value]:
                    if isinstance(item, dict):
                        nested.append((item.get('id'), item))
                    elif isinstance(item, list | tuple) and isinstance(item[-1], dict):
                        nested.append((item[1], item[-1]))
            ids = [rid for rid, _row in nested if rid and isinstance(rid, int)]
            hidden = set(ids) - self._mcp_allowed_ids(field.comodel_name, ids)
            for rid, row in nested:
                if rid in hidden:
                    for key in row.keys() - {'id', 'display_name'}:
                        del row[key]
            if nested:
                self._mcp_restrict_rows(
                    field.comodel_name, [row for _id, row in nested]
                )

    @api.model
    def _mcp_result_rows(self, result: Any) -> list[dict[str, Any]]:
        """Return the record values in the result of a method of the web client."""
        if isinstance(result, list):
            rows = [row for row in result if isinstance(row, dict)]
            return rows + [
                row['value'] for row in rows if isinstance(row.get('value'), dict)
            ]
        if not isinstance(result, dict):
            return []
        rows = [*result.get('records', ()), result.get('value') or {}]
        for group in result.get('groups', ()):
            rows += group.get('__records', ())
            rows += self._mcp_result_rows(group.get('__groups'))
        return rows

    @api.model
    def _mcp_restrict_argument(self, model: str, name: str, value: Any) -> Any:
        """Return a method argument without the fields of unexposed models.

        :raise AccessError: when the argument searches by such a field, or names
            a record outside the record domain.
        """
        if name.endswith('record_id'):
            self._mcp_assert_records_allowed(model, value)
        if name.endswith('domain') and name != 'comodel_domain':
            return self._mcp_restrict_domain(model, value)
        if not isinstance(value, dict):
            return value
        if name == 'groupby_read_specification':
            groups = {spec: {'fields': fields} for spec, fields in value.items()}
            groups = self._mcp_restrict_specification(model, groups)
            return {spec: group['fields'] for spec, group in groups.items()}
        if name.endswith(('specification', 'fields_spec')):
            return self._mcp_restrict_specification(model, value)
        return value

    @api.model
    def _mcp_allowed_ids(self, model: str, ids: list[int]) -> set[int]:
        """Return the ids that fall within the model's configured record domain."""
        extra = self._mcp_record_domain(model)
        if extra is None or not ids:
            return set(ids)
        records = self.env[model].with_context(active_test=False)
        return set(records.search(Domain('id', 'in', ids) & Domain(extra)).ids)

    @api.model
    def _mcp_assert_records_allowed(self, model: str, ids) -> None:
        """Assert every id falls within the model's configured record domain.

        :raise AccessError: when any record lies outside the configured domain.
        """
        ids = normalize_ids(ids)
        allowed = self._mcp_allowed_ids(model, ids)
        forbidden = [rid for rid in ids if rid not in allowed]
        if forbidden:
            raise AccessError(
                self.env._(
                    'Records %(ids)s of %(model)r are not accessible via MCP.',
                    ids=forbidden,
                    model=model,
                )
            )

    @api.model
    def _mcp_merge_method_domain(
        self,
        model: str,
        unbound: Callable,
        args: list,
        kwargs: dict,
    ) -> tuple[list, dict]:
        """Merge the model's record domain into the ``domain`` argument of a method.

        Returns the arguments unchanged for a method that takes no domain.
        """
        signature = inspect.signature(unbound)
        parameter = signature.parameters.get('domain')
        if parameter is None:
            return args, kwargs
        index = list(signature.parameters).index('domain') - 1
        if parameter.kind is parameter.POSITIONAL_OR_KEYWORD and index < len(args):
            args = list(args)
            args[index] = self._mcp_apply_domain(model, args[index])
            return args, kwargs
        kwargs = dict(kwargs)
        kwargs['domain'] = self._mcp_apply_domain(model, kwargs.get('domain') or [])
        return args, kwargs

    @api.model
    def _mcp_call_model_method(
        self,
        target: models.BaseModel,
        method: str,
        unbound: Callable,
        args: list,
        kwargs: dict,
    ) -> Any:
        """Restrict an ``@api.model`` call to the model's configured record domain.

        Merges the domain into the ``domain`` argument and asserts the
        returned records stay inside it.
        """
        model = target._name
        if self._mcp_record_domain(model) is None:
            return super()._mcp_call_model_method(
                target,
                method,
                unbound,
                args,
                kwargs,
            )
        args, kwargs = self._mcp_merge_method_domain(model, unbound, args, kwargs)
        result = super()._mcp_call_model_method(target, method, unbound, args, kwargs)
        if isinstance(result, models.BaseModel) and result._name == model:
            self._mcp_assert_records_allowed(model, result.ids)
        return result

    @api.model
    def _resolve_resource_target(self, uri: str) -> tuple[models.BaseModel, str]:
        """Assert the record behind a resource, or behind an attachment, is exposed via MCP."""
        record, field = super()._resolve_resource_target(uri)
        if record._name != 'ir.attachment':
            self._mcp_assert_records_allowed(record._name, record.ids)
            return record, field
        model, res_id = record.sudo().res_model, record.sudo().res_id
        if model and model not in self._mcp_attachment_exempt_models():
            self._resolve_model(model)
            if res_id:
                self._mcp_assert_records_allowed(model, [res_id])
        return record, field

    @api.model
    def _mcp_assert_path_allowed(
        self,
        model: str,
        path: list[str],
        domain: Any = None,
    ) -> None:
        """Assert every model a field path passes through is readable via MCP.

        With a domain, the related records of its matches are checked as well.

        :raise AccessError: when a related model or record is not exposed.
        """
        source = target = self._resolve_model(model)
        for index, name in enumerate(path[:-1], 1):
            field = target._fields.get(name)
            if not field or not field.relational:
                return
            target = self.with_context(mcp_tool_category='read')._resolve_model(
                field.comodel_name
            )
            extra = self._mcp_record_domain(target._name)
            if extra is None or domain is None:
                continue
            related = target.with_context(active_test=False)
            hidden = related._search([('id', 'not in', related._search(extra))])
            prefix = '.'.join(path[:index])
            matches = source.with_context(active_test=False).search(
                list(Domain(domain) & Domain([(prefix, 'in', hidden)])), limit=1
            )
            self._mcp_assert_records_allowed(target._name, matches.mapped(prefix).ids)

    @api.model
    def _mcp_assert_commands_allowed(self, model: str, values: dict) -> None:
        """Assert the x2many commands in ``values`` only change exposed models.

        :raise AccessError: when a command creates, updates or deletes records
            of a model that is not writable via MCP.
        """
        fields = self._resolve_model(model)._fields
        for name, commands in (values or {}).items():
            field = fields.get(name)
            if not field or field.type not in ('one2many', 'many2many'):
                continue
            for command in commands if isinstance(commands, list | tuple) else []:
                if not isinstance(command, list | tuple) or not command:
                    continue
                if field.type == 'one2many' or command[0] in (0, 1, 2):
                    self._resolve_model(field.comodel_name)
                if command[0] in (1, 2):
                    self._mcp_assert_records_allowed(field.comodel_name, command[1])
                if len(command) > 2 and isinstance(command[2], dict):
                    self._mcp_assert_commands_allowed(field.comodel_name, command[2])

    # ----------------------------------------------------------
    # Functions
    # ----------------------------------------------------------

    @api.model
    def _mcp_export_records(
        self,
        model: str,
        fields: list[str],
        ids=None,
        domain: str | None = None,
        format: str = 'csv',
        limit: int = 1000,
        order: str | None = None,
        delivery: str = 'inline',
    ) -> dict[str, Any]:
        """Refuse an export whose field paths pass through an unexposed model."""
        scope = [('id', 'in', normalize_ids(ids))]
        if not ids:
            scope = self._mcp_apply_domain(model, domain) or []
        for path in fields or []:
            self._mcp_assert_path_allowed(model, path.split('/'), scope)
        return super()._mcp_export_records(
            model,
            fields,
            ids=ids,
            domain=domain,
            format=format,
            limit=limit,
            order=order,
            delivery=delivery,
        )

    @api.model
    def _mcp_read_group(
        self,
        model: str,
        groupby: list[str] | None = None,
        aggregates: list[str] | None = None,
        domain=None,
        limit: int | None = None,
        order: str | None = None,
    ) -> list[dict[str, Any]]:
        """Refuse to group by a field path that passes through an unexposed model."""
        self._mcp_assert_groups_allowed(
            model, groupby, self._mcp_apply_domain(model, domain)
        )
        return super()._mcp_read_group(
            model,
            groupby=groupby,
            aggregates=aggregates,
            domain=domain,
            limit=limit,
            order=order,
        )

    @api.model
    def _mcp_create_records(self, model: str, values: dict[str, Any]) -> dict[str, Any]:
        """Refuse x2many commands that write to an unexposed model."""
        if isinstance(values, dict):
            self._mcp_assert_commands_allowed(model, values)
        return super()._mcp_create_records(model, values)

    @api.model
    def _mcp_update_records(self, model: str, ids, values) -> dict[str, Any]:
        """Refuse x2many commands that write to an unexposed model."""
        if isinstance(values, dict):
            self._mcp_assert_commands_allowed(model, values)
        return super()._mcp_update_records(model, ids, values)

    @api.model
    def _mcp_call_method(
        self,
        model: str,
        method: str,
        ids=None,
        args: str | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """Refuse a call that reads or changes records of an unexposed model.

        The arguments of any method are checked by their name: domains, groups,
        read specifications and the commands in the values to write.
        """
        target = self._resolve_model(model)
        if not self.env['muk_mcp_access.model']._is_active():
            return super()._mcp_call_method(
                model, method, ids=ids, args=args, kwargs=kwargs
            )
        if hasattr(self.env['base'], method) and method not in self.MCP_CHECKED_METHODS:
            if self.env.su:
                raise AccessError(
                    self.env._(
                        'Method %s is not available via MCP with an allowlist.', method
                    )
                )
            self = self.with_context(mcp_access=True)
        positional = list(coerce_json_value(args) or [])
        keyword = dict(coerce_json_value(kwargs) or {})
        self._mcp_assert_defaults_allowed(keyword.get('context') or {})
        virtual = method in ('onchange', 'onchange_batch')
        for value in [*positional, *keyword.values()]:
            for values in value if isinstance(value, list | tuple) else [value]:
                if isinstance(values, dict) and not virtual:
                    for nested in (values, *values.values()):
                        if isinstance(nested, dict):
                            self._mcp_assert_commands_allowed(model, nested)
        unbound = getattr(type(target), method, None)
        names = list(inspect.signature(unbound).parameters) if unbound else []
        if normalize_ids(ids) or getattr(unbound, '_api_model', False):
            names = names[1:]
        positional[: len(names)] = [
            self._mcp_restrict_argument(model, name, value)
            for name, value in zip(names, positional, strict=False)
        ]
        keyword = {
            name: self._mcp_restrict_argument(model, name, value)
            for name, value in keyword.items()
        }
        if method.startswith('search_panel_'):
            field = target._fields.get(keyword.get('field_name') or positional[0])
            keyword['search_domain'] = self._mcp_apply_domain(
                model, keyword.get('search_domain') or []
            )
            if field and field.relational:
                reader = self.with_context(mcp_tool_category='read')
                reader._resolve_model(field.comodel_name)
                keyword['comodel_domain'] = reader._mcp_apply_domain(
                    field.comodel_name, keyword.get('comodel_domain') or []
                )
        values = {**dict(zip(names, positional, strict=False)), **keyword}
        groups = [
            *(values.get(name) for name in ('groupby', 'group_by', 'grouping_sets')),
            (values.get('progress_bar') or {}).get('field'),
            [f'{name}.' for name in values.get('groupby_read_specification') or ()],
        ]
        scope = self._mcp_apply_domain(model, values.get('domain') or [])
        self._mcp_assert_groups_allowed(model, groups, scope)
        result = super()._mcp_call_method(
            model, method, ids=ids, args=positional, kwargs=keyword
        )
        arguments = (*names[: len(positional)], *keyword)
        if any(name.endswith(('specification', 'fields_spec')) for name in arguments):
            self._mcp_restrict_rows(model, self._mcp_result_rows(result))
        return result
