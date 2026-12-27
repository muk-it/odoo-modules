from __future__ import annotations

import secrets
from re import Match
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
    def _mcp_embedded_file(self, reference: Match) -> str:
        """Look the file up as a read, whatever the tool does with it."""
        reader = self.with_context(mcp_tool_category='read')
        return super(MCPMixin, reader)._mcp_embedded_file(reference)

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
    def _mcp_assert_records_allowed(self, model: str, ids) -> None:
        """Assert every id falls within the model's configured record domain.

        :raise AccessError: when any record lies outside the configured domain.
        """
        extra = self._mcp_record_domain(model)
        if extra is None:
            return
        ids = normalize_ids(ids)
        records = self.env[model].with_context(active_test=False)
        allowed = set(records.search(Domain('id', 'in', ids) & Domain(extra)).ids)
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
        """Refuse a method call on a model whose entry does not allow them."""
        if not self.env['muk_mcp_access.model']._is_model_allowed(model, 'call'):
            raise AccessError(
                self.env._(
                    'Methods of %(model)r cannot be called via MCP. An administrator '
                    'can allow it with "Methods" in the model access list.',
                    model=model,
                )
            )
        return super()._mcp_call_method(
            model, method, ids=ids, args=args, kwargs=kwargs
        )
