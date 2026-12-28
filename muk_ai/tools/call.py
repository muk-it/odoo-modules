from __future__ import annotations

import json

TOOL_SUMMARY_MAX_CHARS = 120

TERMINATING_TOOLS = frozenset(
    {
        'open_record',
        'open_view',
        'open_action',
        'show_notification',
    }
)

CAPABILITY_TOOLS = frozenset(
    {
        'generate_image',
        'web_search',
    }
)

DEFAULT_ESSENTIAL_TOOLS = (
    'ask_user',
    'describe_model',
    'list_models',
    'open_action',
    'open_record',
    'open_view',
    'read_group',
    'read_records',
    'read_resource',
    'search_count',
    'search_read',
)

FILES_BLOCK = (
    '<files>\n'
    'NEVER write file contents yourself: no `data:` URIs, no hand-written '
    'base64. Base64 you compose is always corrupt, and the chat strips '
    '`data:` links, so the user gets a dead link and a broken file.\n'
    'To give the user a file, call the tool that produces it (see '
    '<available_tools> for the exporting and reporting tools). Such a tool '
    'returns a `url`; link that URL directly, e.g. '
    '[Download](/web/content/42?download=1). Always include that link: it is '
    'how the user opens the file, and the file also appears in the '
    'Attachments panel of the chat.\n'
    'To read a stored file back yourself, pass its `attachment_id` to '
    'read_resource as `odoo://attachment/<id>`.\n'
    '</files>'
)

WORDING_BLOCK = (
    '<wording>\n'
    'Write for the person using Odoo, not for a developer, also while you '
    'work. Name a field by its label, a language by its name ("German", not '
    '`de_DE`), a record or file by its display name, a skill by its label '
    'and a step by what it does. Never show a tool or skill name, a technical '
    'model or field name, a language code, an id or an internal marker such '
    'as `verified` unless the user asks for it.\n'
    '</wording>'
)

AVAILABLE_TOOLS_PREAMBLE = (
    (
        'This list is COMPLETE: every tool the session can call is either in '
        'your `tools` array (immediately callable) or listed below. Do NOT '
        'call list_models or any other tool to look for tools - every name '
        'is here.'
    ),
    (
        'To use a tool listed below, call tool_load with a `call` argument '
        'that loads the schema AND executes the tool in ONE round-trip:'
    ),
    'tool_load(names=["<tool>"], call={name: "<tool>", arguments: {...}})',
    (
        'Returns {loaded: {...}, call: {output: <result>}}. No follow-up '
        'turn. This is the strongly preferred shape for any deferred tool - '
        'never load and then call in two separate rounds when one will do.'
    ),
    (
        'Each line below is `name(arguments): summary`, where `*` marks a '
        'required argument. Pass ONLY the arguments listed for that tool - '
        'anything else is rejected. The summary is abbreviated; tool_load '
        'returns the full schema.'
    ),
)

TOOL_LOAD_TOOL = {
    'name': 'tool_load',
    'description': (
        "Fetch full schemas for tool names listed in the system prompt's "
        '<available_tools> block. ONLY for names in that block: a tool '
        'already in your tools array is callable directly and must never '
        'be passed to tool_load. Use exact names, with no namespace '
        'prefix. Returns '
        '{loaded: {name: {description, inputSchema}}, unknown: [name, ...]} '
        'and, when `call` is provided, the inline result of executing '
        'one of the loaded tools in the same round-trip - always prefer '
        'that one-round-trip shape when loading a tool you intend to '
        'call (it skips an extra agent loop iteration). Once a name is '
        'loaded its schema stays in the tools array for the rest of the '
        'session - never reload it.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'names': {
                'type': 'array',
                'items': {'type': 'string'},
                'minItems': 1,
                'description': (
                    'One or more tool names from the <available_tools> '
                    'list, exactly as written there. Load multiple at '
                    'once when you may need any of them - saves '
                    'round-trips.'
                ),
            },
            'call': {
                'type': 'object',
                'description': (
                    'Optional: also execute one of the just-loaded '
                    'tools in this same response. The model receives '
                    "the schema AND the tool's result back in one "
                    'function_call_output, no follow-up turn needed. '
                    'Strongly preferred for one-shot lookups.'
                ),
                'properties': {
                    'name': {
                        'type': 'string',
                        'description': (
                            'Tool name to execute. MUST be one of the '
                            'names being loaded in this call.'
                        ),
                    },
                    'arguments': {
                        'type': 'object',
                        'description': "Arguments for that tool's call.",
                    },
                },
                'required': ['name'],
            },
        },
        'required': ['names'],
    },
}


READ_RESULT_TOOL = {
    'name': 'read_tool_result',
    'description': (
        'Read more of an earlier tool result that was shortened to save '
        'context. Pass the call_id its notice names. Read only what you need: '
        'search for a text, or page on with the reported offset.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'call_id': {
                'type': 'string',
                'description': 'The call_id named in the shortened result.',
            },
            'offset': {
                'type': 'integer',
                'default': 0,
                'description': 'Character to start at.',
            },
            'search': {
                'type': 'string',
                'description': (
                    'Start at the next place this text occurs from the offset '
                    'on, ignoring case.'
                ),
            },
        },
        'required': ['call_id'],
    },
}


ASK_USER_TOOL = {
    'name': 'ask_user',
    'description': (
        'Pause the agent to ask the human a clarifying question. Use this '
        'when the request is ambiguous, when you need a concrete value the '
        'user has not provided, or when you need a yes/no confirmation '
        'before continuing. The session pauses in waiting state; the next '
        "session turn will contain the user's answer. Never call ask_user "
        'after calling other tools in the same round - ask before acting, '
        'not after. Ask through this tool, never as a question at the end '
        'of an answer, and pass the values the user picks from as '
        '`options`.\n\n'
        'When you are about to perform an action you yourself judge as '
        'destructive, irreversible, or wide-impact (bulk update, mass '
        'delete, calling a state-changing method on financial records, '
        'sending external messages, etc.), ALWAYS pre-confirm by calling '
        "ask_user with `resolution='yesno'` and a structured `preview`. "
        'The UI then renders the rich diff card with Approve / Reject '
        'buttons instead of a plain text question. A write on a model the '
        'runtime block lists under the approval gate is the exception: '
        'call the write tool directly, the system asks the user for you.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'question': {
                'type': 'string',
                'description': 'A single clear question the user can answer in plain text.',
            },
            'options': {
                'type': 'array',
                'items': {'type': 'string'},
                'description': (
                    'Optional predefined answers. The UI renders each as a '
                    'clickable button that submits the option text as the '
                    'answer. Keep them short (a few words). Use this when '
                    'the answer is one of a small enumerable set.'
                ),
            },
            'resolution': {
                'type': 'string',
                'enum': ['text', 'multiple', 'yesno'],
                'description': (
                    'How the user will resolve the question. "text" '
                    '(default) accepts a free-text answer; "multiple" lets '
                    'the user tick several `options` and answers with them '
                    'comma-separated; "yesno" shows '
                    'Approve / Allow-for-session / Reject buttons - use '
                    'when you need explicit confirmation before a '
                    'destructive or irreversible action.'
                ),
            },
            'preview': {
                'type': 'object',
                'description': (
                    'Optional structured preview of what will happen if '
                    'the user confirms. The UI renders it as a rich card '
                    'with a field-by-field diff or list of targets. '
                    'Strongly recommended when resolution="yesno". '
                    'Shape: {"kind": "update"|"delete"|"create"|"call", '
                    '"model": "res.model", "model_label": "Display Name", '
                    '"title": "Update 3 Sales Order(s)", '
                    '"targets": [{"id": 1, "display_name": "SO/001"}, ...], '
                    '"changes": [{"field": "state", "label": "Status", '
                    '"from": "Draft", "to": "Confirmed"}, ...]  // for update; '
                    '"properties": [{"field": "...", "label": "...", "value": "..."}, ...]  // for create; '
                    '"method": "action_post"  // for call}.'
                ),
            },
        },
        'required': ['question'],
    },
}


_PREVIEW_LIST_FIELDS = {
    'update': ('targets', 'changes'),
    'delete': ('targets',),
    'call': ('targets',),
    'create': ('properties',),
}


def clean_ask_preview(preview) -> dict | None:
    """Coerce a model-supplied ask_user preview into the renderable shape."""
    if not isinstance(preview, dict):
        return None
    kind = preview.get('kind')
    if kind not in _PREVIEW_LIST_FIELDS:
        return None
    cleaned = {
        key: value
        for key, value in preview.items()
        if isinstance(key, str) and isinstance(value, (str, int, float, bool))
    }
    for field in _PREVIEW_LIST_FIELDS[kind]:
        value = preview.get(field)
        cleaned[field] = (
            [item for item in value if isinstance(item, dict)]
            if isinstance(value, list)
            else []
        )
    return cleaned


def summarize_tool_description(description) -> str:
    """Return a one-line tool summary bounded to ``TOOL_SUMMARY_MAX_CHARS``.

    Prefers the first sentence, then hard-truncates on a word boundary: some
    descriptions run for paragraphs with no early full stop, and tools defined
    as ``muk_mcp.tool`` records carry user-authored text of any length.
    """
    text = ' '.join(str(description or '').split())
    stop = text.find('. ')
    if 0 < stop < TOOL_SUMMARY_MAX_CHARS:
        return text[: stop + 1]
    if len(text) > TOOL_SUMMARY_MAX_CHARS:
        return text[: TOOL_SUMMARY_MAX_CHARS - 1].rsplit(' ', 1)[0] + '...'
    return text


def format_tool_signature(name: str, schema) -> str:
    """Return ``name(arg, required_arg*)`` for a tool's input schema.

    A schema stored on a ``muk_mcp.tool`` record is user-authored, so its
    shape is checked as ``sanitize_json_schema`` does.
    """
    properties = schema.get('properties') if isinstance(schema, dict) else None
    if not isinstance(properties, dict) or not properties:
        return name
    required = schema.get('required')
    required = set(required) if isinstance(required, list) else set()
    args = ', '.join(f'{arg}*' if arg in required else arg for arg in properties)
    return f'{name}({args})'


def _is_json_type(value, kind) -> bool:
    """Tell whether a value has a JSON schema type; an unknown type allows any."""
    if isinstance(value, bool):
        return kind == 'boolean'
    return {
        'string': isinstance(value, str),
        'integer': isinstance(value, int),
        'number': isinstance(value, (int, float)),
        'array': isinstance(value, list),
        'object': isinstance(value, dict),
        'null': value is None,
    }.get(kind, True)


def schema_type_mismatches(arguments, schema) -> list[str]:
    """Return ``name must be <type>`` for each argument of a type the schema refuses."""
    properties = schema.get('properties') if isinstance(schema, dict) else None
    if not isinstance(arguments, dict) or not isinstance(properties, dict):
        return []
    mismatches = []
    for name, value in arguments.items():
        declared = (properties.get(name) or {}).get('type')
        kinds = declared if isinstance(declared, list) else [declared]
        if declared and not any(_is_json_type(value, kind) for kind in kinds):
            mismatches.append(f'{name} must be {" or ".join(map(str, kinds))}')
    return mismatches


def build_tool_call_output(call_id: str, output) -> dict:
    """Build a ``function_call_output`` item, serializing non-string output as JSON."""
    serialized = output if isinstance(output, str) else json.dumps(output, default=str)
    return {
        'type': 'function_call_output',
        'call_id': call_id,
        'output': serialized,
    }


IMAGE_OPTIONS = {
    'quality': {
        'description': 'Rendering quality. Omit for the model default.',
        'enum': ('low', 'medium', 'high'),
    },
    'background': {
        'description': 'Background handling. Omit for the model default.',
        'enum': ('transparent', 'opaque'),
    },
}
