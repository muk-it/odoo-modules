from __future__ import annotations

import base64
import contextlib
import json
import re
from collections.abc import Container

import urllib3

from odoo import fields, models
from odoo.api import Environment
from odoo.exceptions import ConcurrencyError, UserError
from odoo.sql_db import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY
from odoo.tools import SQL, config

from odoo.addons.muk_ai.tools.attachment import (
    ATTACHMENT_REF_MAX_BYTES,
    ATTACHMENT_REF_RE,
    IMAGE_MIMETYPES,
    TOOL_VISION_MAX_B64_CHARS,
    TOOL_VISION_MAX_IMAGES,
    URL_REF_RE,
    tool_file_payload,
)
from odoo.addons.muk_ai.tools.call import (
    READ_RESULT_TOOL,
    TOOL_LOAD_TOOL,
    build_tool_call_output,
    clean_ask_preview,
    schema_type_mismatches,
)
from odoo.addons.muk_ai.tools.conversation import (
    OUTPUT_WHOLE_CHARS,
    order_outputs,
    shorten_output,
)
from odoo.addons.muk_ai.tools.runtime import (
    MAX_TOOL_CALLS_PER_ROUND,
    TOOL_RESULT_MAX_CHARS,
    TOOL_ROUND_MAX_CHARS,
)
from odoo.addons.muk_ai.tools.sources import extract_sources
from odoo.addons.muk_ai.tools.url_fetch import fetch_url
from odoo.addons.muk_ai.tools.vision import (
    VISION_UNAVAILABLE,
    append_note,
    file_specs,
    strip_files,
)
from odoo.addons.muk_mcp.core.tool import get_tool_index


class AISessionTool(models.AbstractModel):
    """Tool rounds of a chat: dispatch, approvals, client actions and results."""

    _name = 'muk_ai.session.tool'
    _description = 'AI Session Tools'
    _explanation = (
        'The part of a chat that runs the tools the model calls, pauses for '
        'approvals, questions and client actions, and records the results.'
    )

    # ----------------------------------------------------------
    # Properties
    # ----------------------------------------------------------

    @property
    def PRIVATE_ASK_KEYS(self) -> tuple[str, ...]:
        """Return the keys of a pending ask that never reach the client."""
        return (
            'arguments',
            'tool_calls',
            'outputs',
            'resume_index',
            'has_terminating',
            'results',
        )

    @property
    def SKIP_REASONS(self) -> dict[str, str]:
        """Return what a tool call skipped behind a pausing call is answered with."""
        return {
            'ask_user': 'skipped: ask_user pending, call again after user answer',
            'client': (
                'skipped: client action pending, call again after the client responds'
            ),
            'approval': (
                'skipped: approval required, call again after the pending client '
                'actions complete'
            ),
            'terminating': (
                'skipped: terminating tool already ran; emit a short summary and stop'
            ),
            'limit': (
                f'skipped: only {MAX_TOOL_CALLS_PER_ROUND} tool calls run per reply, '
                'make this call again in your next reply'
            ),
        }

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    pending_ask = fields.Json(
        string='Pending Ask',
        readonly=True,
        copy=False,
    )

    approved_signatures = fields.Json(
        string='Approved Signatures',
        readonly=True,
    )

    deferred_vision_attachment_ids = fields.Json(
        string='Deferred Vision Attachments',
        readonly=True,
    )

    disabled_tool_sources = fields.Json(
        string='Switched Off Tools',
        help='Keys of the tool sources switched off for this chat.',
        readonly=True,
    )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _tool_source_enabled(self, key: str) -> bool:
        """Return whether the tool source ``key`` is switched on for this chat."""
        return key not in (self.disabled_tool_sources or [])

    def _tool_sources(self) -> list[dict]:
        """Return the tool sources a user can switch off for this chat.

        A source is ``{key, section, icon, label, hint, enabled}``, a connector also
        lists its ``items``; the abilities listed are those the agent has.
        """
        agent = self.agent_id
        abilities = [
            (
                'web_search',
                'explore',
                self.env._('Web search'),
                self.env._('Search the web for current information'),
                agent._web_search_route(),
            ),
            (
                'image_generation',
                'image',
                self.env._('Images'),
                self.env._('Create images from a description'),
                agent._resolve_model_for('image'),
            ),
            (
                'code_interpreter',
                'terminal',
                self.env._('Code interpreter'),
                self.env._('Run code to calculate and analyse data'),
                agent._code_interpreter_route(),
            ),
        ]
        section = self.env._('Abilities')
        return [
            {
                'key': key,
                'section': section,
                'icon': icon,
                'label': label,
                'hint': hint,
                'enabled': self._tool_source_enabled(key),
            }
            for key, icon, label, hint, available in abilities
            if available
        ]

    def _tool_dispatch_context(self) -> dict:
        """Return the context keys threaded through tool dispatch."""
        return {'muk_mcp_session_id': self.id}

    def _tool_dispatch_env(self) -> Environment:
        """Return the environment tool calls run in: the chat's own, with its keys.

        Extension modules narrow it: a chat run on behalf of someone else calls
        its tools with that person's rights.
        """
        return self.env(context={**self.env.context, **self._tool_dispatch_context()})

    def _enforce_tool_scope(self) -> str | None:
        """Return the MCP scope tool calls are capped at, or ``None`` for all.

        Extension modules narrow this per session: a session started from an
        untrusted surface stays read-only whatever its agent is allowed to do.
        """
        return 'read' if self.agent_id.read_only else None

    def _can_ask_user(self) -> bool:
        """Return whether this session may stop and put a question to a human.

        Extension modules answer ``False`` for a session nobody is watching; the
        dispatcher refuses a call the model emits anyway.
        """
        return True

    def _pending_ask_queues_input(self, pending: dict | None = None) -> bool:
        """Tell whether typed input queues behind the pending ask."""
        pending = self.pending_ask if pending is None else pending
        return (pending or {}).get('kind') in ('approval', 'client_action')

    def _public_pending_ask(self, pending: dict | None = None) -> dict | None:
        """Return the pending ask payload stripped of internal keys."""
        pending = self.pending_ask if pending is None else pending
        if not pending:
            return None
        public = {
            key: value
            for key, value in pending.items()
            if key not in self.PRIVATE_ASK_KEYS
        }
        if isinstance(public.get('actions'), list):
            results = pending.get('results') or {}
            public['actions'] = [
                {
                    'call_id': action.get('call_id'),
                    'name': action.get('name'),
                    'done': action.get('call_id') in results,
                }
                for action in public['actions']
            ]
        public['queues_input'] = self._pending_ask_queues_input(pending)
        return public

    def _resolve_value_refs(self, arguments: dict) -> tuple[dict, list[str]]:
        """Inline the attachment and URL references found in tool arguments.

        An attachment is inlined only when the tools may read it.

        :return: the resolved arguments and the preview URL of each reference
        """
        previews = []
        env = self._tool_dispatch_env()

        def resolve(value) -> object:
            """Return the value with every reference it holds inlined as base64."""
            if isinstance(value, dict):
                return {key: resolve(item) for key, item in value.items()}
            if isinstance(value, list):
                return [resolve(item) for item in value]
            if not isinstance(value, str):
                return value
            if match := ATTACHMENT_REF_RE.match(value):
                attachment = env['ir.attachment'].browse(int(match.group(1)))
                attachment = attachment.exists()
                if not attachment or not attachment.has_access('read'):
                    return value
                attachment = attachment.sudo()
                if (
                    attachment.raw
                    and attachment.file_size <= ATTACHMENT_REF_MAX_BYTES
                    and (
                        not attachment.mimetype
                        or attachment._ai_strategy_for(attachment.mimetype)
                    )
                ):
                    previews.append(f'/web/image/{attachment.id}')
                    return attachment.raw.to_base64()
            elif match := URL_REF_RE.match(value):
                try:
                    result = fetch_url(match.group(1))
                except (UserError, urllib3.exceptions.HTTPError):
                    return value
                previews.append(match.group(1))
                return base64.b64encode(result.body).decode()
            return value

        return resolve(arguments), previews

    def _dispatch_tool_call(self, name: str, arguments: dict, call_id: str) -> tuple:
        """Execute a tool call and return its output and success flag.

        The chat's own context keys win over those of the tool arguments.
        """
        if name == TOOL_LOAD_TOOL['name']:
            output = self._dispatch_tool_load(arguments, call_id)
            return output, 'error' not in output
        if name == READ_RESULT_TOOL['name']:
            return self._read_tool_result(arguments)
        arguments, previews = self._resolve_value_refs(arguments)
        bound = self._tool_dispatch_context()
        if isinstance(arguments, dict) and isinstance(
            context := arguments.get('context'), dict
        ):
            arguments = {
                **arguments,
                'context': {k: v for k, v in context.items() if k not in bound},
            }
        try:
            tool_env = self._tool_dispatch_env()
            text, _info = tool_env['muk_mcp.tool']._call(
                name, arguments, tool_env, enforce_scope=self._enforce_tool_scope()
            )
        except (*PG_CONCURRENCY_EXCEPTIONS_TO_RETRY, ConcurrencyError):
            raise
        except Exception as error:
            return {'error': str(error)}, False
        self._maybe_publish_ui_action(text, name, call_id)
        self._maybe_publish_record_written(name)
        self._settle_tool_cost(text)
        if previews and isinstance(text, str):
            text += '\n\n' + '\n\n'.join(f'![image set]({url})' for url in previews)
        elif previews and isinstance(text, dict):
            text = {**text, 'image_previews': previews}
        return text, True

    def _tool_result_limit(self) -> int:
        """Return how many characters of one tool result the model is sent."""
        return max(
            OUTPUT_WHOLE_CHARS,
            min(TOOL_RESULT_MAX_CHARS, self._resolve_context_window() // 2),
        )

    def _read_tool_result(self, arguments: dict) -> tuple:
        """Return a page of a logged tool result and the success flag.

        A searched text is also found where JSON escapes it, like umlauts.
        """
        call_id = str(arguments.get('call_id') or '')
        self.env['muk_ai.session.event'].flush_model()
        rows = self.env.execute_query(
            SQL(
                """
                SELECT payload->'result' FROM muk_ai_session_event
                WHERE session_id = %s AND payload->>'call_id' = %s
                AND kind IN ('tool_result', 'client_action_result')
                ORDER BY sequence DESC LIMIT 1
                """,
                self.id,
                call_id,
            )
        )
        if not rows:
            return {
                'error': f'No tool result is stored for call_id {call_id!r}.'
            }, False
        text = build_tool_call_output(call_id, rows[0][0])['output']
        offset = arguments.get('offset')
        offset = max(offset, 0) if isinstance(offset, int) else 0
        if search := str(arguments.get('search') or ''):
            escaped = re.escape(json.dumps(search)[1:-1]).replace(r'\\', r'\\+')
            match = re.compile(f'{re.escape(search)}|{escaped}', re.IGNORECASE).search(
                text, offset
            )
            if not match:
                return {'error': f'{search!r} does not occur from {offset} on.'}, False
            offset = match.start()
        page = text[offset : offset + self._tool_result_limit() // 2]
        return (
            f'[characters {offset}-{offset + len(page)} of {len(text)}]\n{page}',
            True,
        )

    @staticmethod
    def _resolve_tool_name(name: str, known: Container) -> str | None:
        """Match a requested tool name against ``known``, tolerating a namespace prefix."""
        if name in known:
            return name
        if '.' in name and (bare := name.rpartition('.')[2]) in known:
            return bare
        return None

    @staticmethod
    def _inline_call(spec: dict) -> tuple[str, object]:
        """Return the requested tool name and the arguments of a ``tool_load`` call."""
        arguments = spec.get('arguments')
        if arguments is None:
            arguments = {
                k: v for k, v in spec.items() if k not in ('name', 'arguments')
            }
        return str(spec.get('name') or '').strip(), arguments

    def _dispatch_tool_load(self, arguments: dict, call_id: str) -> dict:
        """Load tool schemas by name and optionally run an inline call."""
        requested = arguments.get('names') if isinstance(arguments, dict) else None
        names = [
            str(item).strip()
            for item in (requested if isinstance(requested, list) else [])
            if isinstance(item, (str, int)) and str(item).strip()
        ]
        if not names:
            return {
                'error': "Argument 'names' must be a non-empty list of tool name strings."
            }
        catalog = {entry['name']: entry for entry in self._get_filtered_catalog()}
        loaded, unknown = {}, []
        for name in names:
            if resolved := self._resolve_tool_name(name, catalog):
                loaded[resolved] = {
                    'description': catalog[resolved].get('description') or '',
                    'inputSchema': catalog[resolved].get('inputSchema')
                    or {'type': 'object', 'properties': {}},
                }
            else:
                unknown.append(name)
        if loaded:
            self.expanded_tool_names = list(
                dict.fromkeys([*(self.expanded_tool_names or []), *loaded])
            )
        response = {'loaded': loaded, 'unknown': unknown}
        if unknown and not loaded:
            response['error'] = (
                'No name resolved to a tool this session can call: '
                f'{", ".join(unknown)}. Use the exact names from the '
                '<available_tools> block, with no namespace prefix. Tools '
                'already in your tools array are callable directly and must '
                'not be loaded.'
            )
        if call_spec := arguments.get('call'):
            response['call'] = self._dispatch_tool_load_inline_call(
                call_spec, loaded, call_id
            )
        return response

    def _dispatch_tool_load_inline_call(
        self, call_spec, loaded: dict, parent_call_id: str
    ) -> dict:
        """Execute a tool call bundled into a ``tool_load`` request.

        Its file payload is stored and a long result shortened here, so the
        nested result reaches the model like one of a direct call.
        """
        if not isinstance(call_spec, dict):
            return {
                'error': '`call` must be an object with `name` and optional `arguments`.'
            }
        requested, arguments = self._inline_call(call_spec)
        if not requested:
            return {'error': '`call.name` is required.'}
        if not (target := self._resolve_tool_name(requested, loaded)):
            return {
                'error': (
                    f'`call.name` {requested!r} must be one of the just-loaded names; '
                    'include it in `names` and try again.'
                )
            }
        if not isinstance(arguments, dict):
            return {'error': '`call.arguments` must be an object.'}
        if mismatches := schema_type_mismatches(
            arguments, loaded[target].get('inputSchema')
        ):
            return {
                'error': (
                    f'not run: {", ".join(mismatches)}. Call {target} again with '
                    'arguments of its schema in `loaded`.'
                )
            }
        call = {
            'name': target,
            'arguments': arguments,
            'call_id': f'{parent_call_id}__{target}',
        }
        self._record_tool_call(call)
        result, ok = self._dispatch_tool_call(target, arguments, call['call_id'])
        result = self._persist_tool_file(result)
        self._append_tool_result(call, result, result)
        output = build_tool_call_output(call['call_id'], result)
        if len(output['output']) > self._tool_result_limit():
            result = shorten_output(output)['output']
        return {'name': target, 'output': result, 'ok': ok}

    def _maybe_publish_ui_action(self, text, name: str, call_id: str) -> None:
        """Publish a UI action when a tool returns an Odoo action payload.

        A terminating tool also pins the view its action opens.
        """
        try:
            action = json.loads(text) if isinstance(text, str) else None
        except ValueError:
            return
        if isinstance(action, dict) and str(action.get('type')).startswith(
            'ir.actions.'
        ):
            self._publish_event(
                'ui_action', {'call_id': call_id, 'name': name, 'action': action}
            )
            if name in self._get_terminating_tools() and (
                payload := self._view_context_from_action(name, action)
            ):
                self._write_view_context(payload)

    def _maybe_publish_record_written(self, name: str) -> None:
        """Tell the screens showing the pinned record that a write tool ran."""
        pinned = self.view_context or {}
        if (
            pinned.get('id')
            and get_tool_index(self.env).get(name, {}).get('category') == 'write'
        ):
            self._publish_event(
                'record_written', {'model': pinned['model'], 'id': pinned['id']}
            )

    def _view_context_from_action(self, tool_name: str, action: dict) -> dict | None:
        """Derive a view-context payload from an Odoo action, or ``None``."""
        if not (res_model := action.get('res_model')):
            return None
        if tool_name == 'open_record' or action.get('view_mode') == 'form':
            if not (res_id := action.get('res_id')):
                return None
            record = self.env[res_model].browse(int(res_id)).exists()
            return {
                'kind': 'record',
                'model': res_model,
                'id': int(res_id),
                'display_name': (record.has_access('read') and record.display_name)
                or str(res_id),
            }
        payload = {
            'kind': 'list',
            'model': res_model,
            'view_type': (action.get('view_mode') or '').split(',')[0] or 'list',
        }
        if isinstance(domain := action.get('domain'), list) and domain:
            payload['domain'] = domain
        if (action_id := action.get('id')) and tool_name == 'open_action':
            payload.update(kind='action', action_id=action_id)
        return payload

    def _settle_tool_cost(self, text) -> None:
        """Count the ``cost`` of a tool result on the chat and its turn budget.

        Each block names the model that priced it; the tool booked it on the
        monthly ledger already.
        """
        if not isinstance(text, str) or '"cost"' not in text:
            return
        try:
            cost = json.loads(text).get('cost')
        except (ValueError, AttributeError):
            return
        for block in cost if isinstance(cost, list) else [cost]:
            if not (
                isinstance(block, dict)
                and isinstance(block.get('model_id'), int)
                and isinstance(block.get('usage'), dict)
            ):
                continue
            if record := self.env['muk_ai.model'].browse(block['model_id']).exists():
                self._accrue_usage(block['usage'], record, booked=True)

    def _persist_tool_file(self, result) -> object:
        """Store a tool's file payload and swap its base64 for a download URL.

        The registry JSON-encodes a tool's dict result, so the payload usually
        arrives as text and is decoded before the swap. The reported mimetype is
        the stored one, not the transport content type the tool sent.
        """
        if isinstance(result, str):
            if 'content_base64' not in result:
                return result
            try:
                parsed = json.loads(result)
            except ValueError:
                return result
            stored = self._persist_tool_file(parsed)
            return result if stored is parsed else json.dumps(stored, indent=2)
        if not (payload := tool_file_payload(result)):
            return result
        rest = {key: value for key, value in result.items() if key != 'content_base64'}
        try:
            attachment = (
                self.env['ir.attachment']
                .sudo()
                ._ai_store_binary(
                    payload['filename'],
                    payload['mimetype'],
                    payload['data_b64'],
                    res_id=self.id,
                    ai_generated=result.get('ai_generated') is True,
                )
            )
        except UserError as error:
            return {**rest, 'error': str(error)}
        stored = {
            **rest,
            'mimetype': attachment.mimetype,
            'attachment_id': attachment.id,
            'url': f'/web/content/{attachment.id}?download=1',
        }
        if attachment.mimetype in IMAGE_MIMETYPES:
            stored['image_url'] = f'/web/image/{attachment.id}'
        return stored

    def _append_tool_output_with_vision(
        self, outputs: list, call_id: str, result
    ) -> object:
        """Append a tool output, holding its files back until the round ends.

        Files are stored, images shown in the chat, and the files the model can
        read passed to it; a long result is sent as a preview.
        :return: the cleaned, text-only result for event logging
        """
        result = self._persist_tool_file(result)
        cleaned = strip_files(result)
        attachments = self.env['ir.attachment']
        specs = file_specs(result)
        for spec in specs[:TOOL_VISION_MAX_IMAGES]:
            data = spec['data']
            if data.startswith('data:'):
                data = data.partition(',')[2]
            if not 0 < len(data) <= TOOL_VISION_MAX_B64_CHARS:
                continue
            with contextlib.suppress(UserError):
                attachments |= (
                    self.env['ir.attachment']
                    .sudo()
                    ._ai_create_from_upload(
                        spec['name'], spec['mimetype'], data, res_id=self.id
                    )
                )
        if images := attachments.filtered(
            lambda attachment: attachment.mimetype in IMAGE_MIMETYPES
        ):
            self._append_event(
                {
                    'kind': 'tool_images',
                    'call_id': call_id,
                    'images': [
                        {'url': f'/web/image/{image.id}', 'name': image.name}
                        for image in images
                    ],
                }
            )
        for file in attachments:
            cleaned = append_note(
                cleaned, f'Stored file {file.name}: odoo://attachment/{file.id}'
            )
        vision = bool(attachments) and self._resolve_provider().supports_vision
        if specs and not vision:
            cleaned = append_note(cleaned, VISION_UNAVAILABLE)
        output = build_tool_call_output(call_id, cleaned)
        room = TOOL_ROUND_MAX_CHARS - sum(len(item['output']) for item in outputs)
        limit = max(OUTPUT_WHOLE_CHARS, min(self._tool_result_limit(), room))
        if len(output['output']) > limit:
            cleaned = output['output']
            output = shorten_output(output)
        outputs.append(output)
        if vision:
            self.deferred_vision_attachment_ids = list(
                dict.fromkeys(
                    [*(self.deferred_vision_attachment_ids or []), *attachments.ids]
                )
            )
        return cleaned

    def _flush_deferred_vision(self, outputs: list) -> list:
        """Return ``outputs`` with the round's held-back images in one user entry."""
        if not (ids := self.deferred_vision_attachment_ids):
            return outputs
        self.deferred_vision_attachment_ids = False
        entry = self._build_user_entry(
            None, self.env['ir.attachment'].browse(ids).exists()
        )
        return [*outputs, {**entry, '_vision_entry': True}] if entry else outputs

    def _append_tool_result(self, call: dict, result, logged) -> None:
        """Append the transcript event of a tool result with the sources it cites.

        The source icon is the app a record belongs to, which only the server
        can tell.
        """
        event = {
            'kind': 'tool_result',
            'name': call['name'],
            'result': logged,
            'call_id': call['call_id'],
        }
        if sources := extract_sources(call['name'], call.get('arguments'), result):
            icons = self.env['ir.model']._ai_source_icons()
            for source in sources:
                if icon := icons.get(source.get('res_model')):
                    source['icon'] = icon
            event['sources'] = sources
        self._append_event(event)

    def _record_tool_result(
        self,
        outputs: list,
        call_id: str,
        name: str,
        output_result,
        log_result=None,
        arguments: dict | None = None,
    ) -> None:
        """Append a tool output and record the matching result event."""
        cleaned = self._append_tool_output_with_vision(outputs, call_id, output_result)
        self._append_tool_result(
            {'call_id': call_id, 'name': name, 'arguments': arguments},
            output_result,
            cleaned if log_result is None else log_result,
        )

    def _log_denied_call(self, call: dict, result: dict) -> None:
        """Write the tool log row of a call the chat refused, as a tool call would."""
        if not config.get('mcp_logging', True):
            return
        arguments = call.get('arguments')
        tool = self.env['muk_mcp.tool'].with_context(**self._tool_dispatch_context())
        self.env['muk_mcp.log'].log(
            **tool._tool_log_values(
                name=call['name'],
                env=self.env,
                arguments=arguments,
                model_name=arguments.get('model')
                if isinstance(arguments, dict)
                else None,
                status='denied',
                text=None,
                info={},
                error=': '.join(
                    filter(None, (result.get('error'), result.get('reason')))
                ),
                duration_ms=0,
            )
        )

    def _record_tool_call(self, call: dict) -> None:
        """Record a tool-call event with any subclass-provided extras."""
        self._append_event(
            {
                'kind': 'tool_call',
                'name': call['name'],
                'arguments': call['arguments'],
                'call_id': call['call_id'],
                **self._tool_call_event_extra(call),
            }
        )

    def _tool_call_event_extra(self, call: dict) -> dict:
        """Return extra fields to attach to a tool-call event."""
        return {}

    def _skip_tool_call(
        self, outputs: list, call: dict, reason: str, log_result=None
    ) -> None:
        """Record a call the round refuses and answer it with the reason."""
        result = {'error': reason, 'skipped': True}
        self._record_tool_call(call)
        self._log_denied_call(call, result)
        self._record_tool_result(
            outputs, call['call_id'], call['name'], result, log_result=log_result
        )

    def _load_mistyped_tool(self, name: str, mismatches: list[str]) -> str:
        """Load the schema of an unloaded tool called with wrong types, asking for a retry."""
        loaded = self._dispatch_tool_load({'names': [name]}, '')['loaded']
        return (
            f'not run: {", ".join(mismatches)}. {name} is loaded now: call it '
            'again with arguments of this schema: '
            f'{json.dumps(loaded[name]["inputSchema"])}'
        )

    def _register_client_action(self, call: dict) -> None:
        """Add a client-executed tool call to the batch awaiting the client."""
        pending = self.pending_ask or {}
        if pending.get('kind') != 'client_action':
            pending = {
                'kind': 'client_action',
                'registered_at': fields.Datetime.to_string(fields.Datetime.now()),
                'actions': [],
                'results': {},
            }
        action = {key: call[key] for key in ('call_id', 'name', 'arguments')}
        self.pending_ask = {**pending, 'actions': [*pending['actions'], action]}
        self._record_tool_call(call)
        self._append_event({'kind': 'client_action', **action})

    def _register_ask_user(self, call: dict) -> None:
        """Register a pending question from an ``ask_user`` tool call."""
        arguments = call['arguments'] or {}
        ask = {
            'call_id': call['call_id'],
            'text': arguments.get('question'),
            'options': arguments.get('options'),
            'resolution': arguments.get('resolution') or 'text',
            'preview': clean_ask_preview(arguments.get('preview')),
        }
        self.pending_ask = {'kind': 'question', **ask}
        self._append_event({'kind': 'ask_user', **ask})

    def _resume_turn(self, continuation: list, event: dict | None = None) -> None:
        """Append a pause's continuation and event, clear it, and resume the turn."""
        self._extend_conversation(continuation)
        if event:
            self._append_event(event)
        self._transition_state(
            'running',
            values={
                'pending_ask': False,
                'claimed_at': False,
                'turn_wallclock_spent': 0.0,
                'turn_cost_spent': 0.0,
            },
        )
        self._trigger_worker()

    def _require_pending_client_action(self, call_id: str | None = None) -> dict:
        """Return the pending client action batch, validating state and call id.

        :raise UserError: when the session is not awaiting this client action
        """
        pending = dict(self.pending_ask or {})
        if self.state != 'waiting' or pending.get('kind') != 'client_action':
            raise UserError(self.env._('Session is not waiting for a client action.'))
        results = pending.get('results') or {}
        if call_id is not None and call_id not in {
            action.get('call_id')
            for action in pending.get('actions') or []
            if action.get('call_id') not in results
        }:
            raise UserError(
                self.env._('Client action call id does not match a pending action.')
            )
        return pending

    def _apply_client_result(self, pending: dict, call_id: str, result) -> None:
        """Record one client tool result and resume once the batch completes."""
        actions = pending.get('actions') or []
        pending['results'] = {**(pending.get('results') or {}), call_id: result}
        self._append_event(
            {
                'kind': 'client_action_result',
                'call_id': call_id,
                'name': next(
                    (a.get('name') for a in actions if a.get('call_id') == call_id),
                    None,
                ),
                'result': strip_files(result),
            }
        )
        if any(action.get('call_id') not in pending['results'] for action in actions):
            self._transition_state('waiting', values={'pending_ask': pending})
            return
        continuation = []
        for action in actions:
            self._append_tool_output_with_vision(
                continuation, action['call_id'], pending['results'][action['call_id']]
            )
        self._resume_turn(self._flush_deferred_vision(order_outputs(continuation)))

    def _check_approval_gate(self, name: str, arguments: dict) -> dict:
        """Gate a tool call, judging a ``tool_load`` request by its inline call.

        A pause the user already approved for this chat is auto-approved.
        """
        if name == TOOL_LOAD_TOOL['name'] and isinstance(arguments.get('call'), dict):
            name, arguments = self._inline_call(arguments['call'])
            name = name.rpartition('.')[2]
        gate = self._tool_gate(name, arguments)
        if gate['action'] == 'pause' and gate['risk']['signature'] in (
            self.approved_signatures or []
        ):
            return {'action': 'auto_approved', 'risk': gate['risk']}
        return gate

    def _tool_gate(self, name: str, arguments: dict) -> dict:
        """Decide whether a tool call dispatches, pauses or is denied.

        A ``deny`` gate carries the ``reason`` the call is answered with.
        """
        approval = self.env['muk_ai.approval']
        if self._effective_approval_mode() == 'off' or not (
            isinstance(arguments, dict)
            and (risk := approval._assess_risk(name, arguments))
        ):
            return {'action': 'dispatch'}
        preview = approval._build_preview(name, arguments) or {'arguments': arguments}
        return {'action': 'pause', 'risk': risk, 'preview': preview}

    def _enter_waiting_approval(
        self,
        call: dict,
        tool_calls: list,
        outputs: list,
        index: int,
        has_terminating: bool,
        gate: dict,
    ) -> None:
        """Pause the round awaiting user approval of a risky tool call."""
        risk = gate['risk']
        ask = {
            'call_id': call['call_id'],
            'text': risk.get('reason') or '',
            'resolution': 'yesno',
            'preview': gate['preview'],
        }
        self._append_event({'kind': 'ask_user', **ask})
        self._transition_state(
            'waiting',
            values={
                'pending_ask': {
                    'kind': 'approval',
                    **ask,
                    'name': call['name'],
                    'arguments': call['arguments'],
                    'risk': risk,
                    'tool_calls': tool_calls,
                    'outputs': outputs,
                    'resume_index': index,
                    'has_terminating': has_terminating,
                }
            },
        )

    def _record_approval_audit(
        self, decision: str, call: dict, risk: dict, reject_reason: str | None = None
    ) -> None:
        """Create an approval audit record for a tool-call decision."""
        arguments = call.get('arguments') or {}
        self.env['muk_ai.approval'].sudo().create(
            {
                'session_id': self.id,
                'agent_id': self.agent_id.id,
                'user_id': self.env.user.id,
                'decision': decision,
                'tool_name': risk.get('tool') or '',
                'res_model': risk.get('model') or '',
                'res_ids': risk.get('ids') or [],
                'method': risk.get('method') or '',
                'reason': risk.get('reason') or '',
                'signature': risk.get('signature') or '',
                'args_proposed': arguments,
                'args_executed': arguments,
                'reject_reason': reject_reason or False,
            }
        )

    def _decide_tool(self, decision: str, reason: str | None = None) -> dict:
        """Apply the user's decision on the pending tool call and resume the round.

        :raise AccessError: when the caller may only read the session
        :raise UserError: when the session is not awaiting approval
        """
        self.check_access('write')
        pending = dict(self.pending_ask or {})
        if self.state != 'waiting' or pending.get('kind') != 'approval':
            raise UserError(self.env._('Session is not waiting for approval.'))
        risk = pending.get('risk') or {}
        if decision == 'approved_session' and (signature := risk.get('signature')):
            self.approved_signatures = [*(self.approved_signatures or []), signature]
        self._record_approval_audit(decision, pending, risk, reject_reason=reason)
        self._append_event(
            {'kind': 'approval', 'call_id': pending['call_id'], 'decision': decision}
        )
        self._resume_tool_round(
            pending, approved=decision != 'rejected', reject_reason=reason
        )
        if self.state == 'running':
            self._trigger_worker()
        return self.get_snapshot()

    def _resume_tool_round(
        self, paused: dict, approved: bool, reject_reason: str | None = None
    ) -> None:
        """Resume a paused tool round after an approval decision.

        :raise UserError: when the session lock cannot be acquired
        """
        with self._session_lock():
            call = {key: paused[key] for key in ('call_id', 'name', 'arguments')}
            outputs = list(paused.get('outputs') or [])
            has_terminating = bool(paused.get('has_terminating'))
            on_client = approved and call['name'] in self._client_tool_names()
            if approved and not on_client:
                has_terminating |= self._dispatch_and_record(call, outputs)
            elif not approved:
                self._record_tool_call(call)
                result = {'error': 'rejected_by_user', 'reason': reject_reason or ''}
                self._log_denied_call(call, result)
                self._record_tool_result(
                    outputs,
                    call['call_id'],
                    call['name'],
                    result,
                    arguments=call['arguments'],
                )
            self._transition_state(
                'running', values={'pending_ask': False, 'claimed_at': False}
            )
            if on_client:
                self._register_client_action(call)
            self._process_tool_round(
                list(paused.get('tool_calls') or []),
                outputs,
                paused.get('resume_index', 0) + 1,
                has_terminating=has_terminating,
            )

    def _execute_tool_call(
        self,
        call: dict,
        tool_calls: list,
        outputs: list,
        index: int,
        has_terminating: bool,
    ) -> bool | None:
        """Run one tool call through the approval gate, then dispatch it or hand it on.

        A client tool joins the client's batch, or is skipped if it would pause it.

        :return: whether a terminating tool ran, ``None`` when the round paused
        """
        gate = self._check_approval_gate(call['name'], call['arguments'])
        if (
            gate['action'] == 'pause'
            and (self.pending_ask or {}).get('kind') == 'client_action'
        ):
            gate = {'action': 'deny', 'reason': self.SKIP_REASONS['approval']}
        if gate['action'] == 'pause':
            self._enter_waiting_approval(
                call, tool_calls, outputs, index, has_terminating, gate
            )
            return None
        if gate['action'] == 'deny':
            self._skip_tool_call(outputs, call, gate['reason'])
            return False
        if gate['action'] == 'auto_approved':
            self._record_approval_audit('auto_approved', call, gate['risk'])
        if call['name'] in self._client_tool_names():
            self._register_client_action(call)
            return False
        return self._dispatch_and_record(call, outputs)

    def _dispatch_and_record(self, call: dict, outputs: list) -> bool:
        """Dispatch a tool call between worker heartbeats and record its result.

        :return: whether a terminating tool ran
        """
        self._record_tool_call(call)
        self._heartbeat_claim()
        result, ok = self._dispatch_tool_call(
            call['name'], call['arguments'], call['call_id']
        )
        self._heartbeat_claim()
        self._record_tool_result(
            outputs, call['call_id'], call['name'], result, arguments=call['arguments']
        )
        return ok and call['name'] in self._get_terminating_tools()

    def _process_tool_round(
        self,
        tool_calls: list,
        outputs: list,
        start_index: int,
        has_terminating: bool = False,
    ) -> bool | None:
        """Run a round of tool calls, returning the terminating state or ``None``.

        ``None`` means the round paused or waits on the user or the client.
        """
        has_ask_user = any(call.get('name') == 'ask_user' for call in tool_calls)
        waiting = (self.pending_ask or {}).get('kind') == 'client_action'
        client_names = self._client_tool_names()
        catalog = {entry.get('name'): entry for entry in self._get_filtered_catalog()}
        offered = set(catalog) | client_names
        offered |= {TOOL_LOAD_TOOL['name'], READ_RESULT_TOOL['name']}
        loaded = set(self._loaded_tool_names())
        for index in range(start_index, len(tool_calls)):
            call = tool_calls[index]
            name, log_result, skip = call['name'], None, None
            if index >= MAX_TOOL_CALLS_PER_ROUND:
                skip = self.SKIP_REASONS['limit']
            elif call.get('_parse_error'):
                skip = call['_parse_error']
            elif name == 'ask_user':
                if not self._can_ask_user():
                    skip = 'ask_user_unavailable'
                elif waiting:
                    skip = 'ask_user_already_pending'
                else:
                    self._register_ask_user(call)
                    waiting = True
                    continue
            elif name not in offered:
                skip = 'tool_not_offered'
            elif name not in loaded and (
                mismatches := schema_type_mismatches(
                    call.get('arguments'), catalog.get(name, {}).get('inputSchema')
                )
            ):
                skip = self._load_mistyped_tool(name, mismatches)
            elif (
                has_ask_user
                or has_terminating
                or (waiting and name not in client_names)
            ):
                skip = self.SKIP_REASONS[
                    'ask_user'
                    if has_ask_user
                    else 'client'
                    if waiting
                    else 'terminating'
                ]
                log_result = {'skipped': True}
            else:
                outcome = self._execute_tool_call(
                    call, tool_calls, outputs, index, has_terminating
                )
                if outcome is None:
                    return None
                has_terminating |= outcome
                waiting = (self.pending_ask or {}).get('kind') == 'client_action'
                if name == TOOL_LOAD_TOOL['name']:
                    client_names = self._client_tool_names()
                continue
            self._skip_tool_call(outputs, call, skip, log_result=log_result)
        ordered = order_outputs(outputs)
        if not waiting:
            ordered = self._flush_deferred_vision(ordered)
        self._extend_conversation(ordered)
        if waiting:
            self._transition_state('waiting')
            return None
        return has_terminating
