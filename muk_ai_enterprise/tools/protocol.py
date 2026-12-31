from __future__ import annotations

import json
import re
import uuid

from odoo.exceptions import UserError

from odoo.addons.muk_ai.tools.attachment import IMAGE_MIMETYPES
from odoo.addons.muk_ai.tools.runtime import sanitize_json_schema
from odoo.addons.muk_ai.tools.sources import web_domain

CARRY_KEY = 'muk_ai'

LINK_RE = re.compile(r'\[([^\]]+)\]\((https?://[^\s)]+)\)')

CITE_LINKS = (
    'Cite the page behind every finding right after it as a Markdown link, the '
    'domain of the page as its text: [example.com](https://example.com/page).'
)


def parts_text(parts: list) -> str:
    """Join the text of message parts; a part may hold any JSON value."""
    return '\n'.join(
        part['text'] if isinstance(part['text'], str) else json.dumps(part['text'])
        for part in parts
        if part['type'] == 'text'
    )


def attachment_block(part: dict) -> dict:
    """Return the canonical attachment block of an inline data part."""
    mimetype = part['mimetype']
    return {
        'type': 'muk_ai_attachment',
        'strategy': 'image' if mimetype in IMAGE_MIMETYPES else 'file',
        'mimetype': mimetype,
        'filename': f'attachment.{mimetype.rpartition("/")[2]}',
        'data_b64': part['data'],
    }


def content_blocks(parts: list) -> list[dict]:
    """Return message parts as canonical content, each image after its path.

    The path is what a model names an existing image by in a tool call.
    """
    blocks = []
    for part in parts:
        if part['type'] == 'text':
            if text := parts_text([part]):
                blocks.append({'type': 'input_text', 'text': text})
        elif part['type'] == 'inline_data':
            if metadata := part.get('metadata'):
                text = f'Attached image: {json.dumps(metadata)}'
                blocks.append({'type': 'input_text', 'text': text})
            blocks.append(attachment_block(part))
    return blocks


def user_items(parts: list) -> list[dict]:
    """Return a user message as canonical items, its tool outputs first."""
    results = [part for part in parts if part['type'] == 'tool_result']
    items = [
        {
            'type': 'function_call_output',
            'call_id': part['tool_call_id'],
            'output': parts_text(part['result']),
        }
        for part in results
    ]
    files = [
        part
        for result in results
        for part in result['result']
        if part['type'] == 'inline_data'
    ]
    if content := content_blocks([*files, *parts]):
        items.append({'role': 'user', 'content': content})
    return items


def assistant_items(message: dict) -> list[dict]:
    """Return an assistant message as canonical items.

    An answer of MuK AI replays the items its provider carried, any other is
    rebuilt from its parts.
    """
    if carry := (message.get('provider_metadata') or {}).get(CARRY_KEY):
        return carry
    items = []
    if text := parts_text(message['content']):
        content = [{'type': 'output_text', 'text': text}]
        items.append({'role': 'assistant', 'content': content})
    items += [
        {
            'type': 'function_call',
            'name': part['name'],
            'arguments': json.dumps(part['args']),
            'call_id': part['call_id'],
        }
        for part in message['content']
        if part['type'] == 'tool_call'
    ]
    return items


def to_inputs(messages: list, instructions: str) -> list[dict]:
    """Convert a conversation of Odoo AI into canonical provider inputs."""
    items = [{'role': 'system', 'content': instructions}]
    for message in messages:
        if message['role'] == 'assistant':
            items += assistant_items(message)
        else:
            items += user_items(message['content'])
    return items


def to_tools(tools: list | None) -> list[dict]:
    """Convert the tools of Odoo AI into a canonical tool schema."""
    return [
        {
            'type': 'function',
            'name': tool['name'],
            'description': tool['instructions'],
            'parameters': sanitize_json_schema(tool['schema']),
        }
        for tool in tools or []
    ]


def cite_links(text: str) -> dict:
    """Return a text part whose Markdown links are web sources of Odoo AI."""
    sources = {}

    def cite(match: re.Match) -> str:
        """Replace a link by the id of its source, keeping a label of its own."""
        label, url = match.groups()
        key = uuid.uuid4().hex[:8]
        named = '.' in label and ' ' not in label
        sources[key] = {'url': url, 'source_name': label if named else web_domain(url)}
        return f'[WEB_SOURCE:{key}]' if named else f'{label} [WEB_SOURCE:{key}]'

    return {'type': 'text', 'text': LINK_RE.sub(cite, text), 'sources': sources}


def to_message(result: dict, cited: bool = False) -> dict:
    """Convert a provider result into an assistant message of Odoo AI.

    :param cited: turn the links of the answer into web sources
    :raise UserError: when the arguments of a tool call are incomplete
    """
    for call in result['tool_calls']:
        if error := call.get('_parse_error'):
            raise UserError(error)
    content = []
    if text := result['text']:
        content.append(cite_links(text) if cited else {'type': 'text', 'text': text})
    content += [
        {
            'type': 'tool_call',
            'name': call['name'],
            'args': call['arguments'],
            'call_id': call['call_id'],
        }
        for call in result['tool_calls']
    ]
    return {
        'role': 'assistant',
        'content': content or [{'type': 'text', 'text': ''}],
        'provider_metadata': {CARRY_KEY: result['carry_inputs']},
    }


def image_size(aspect_ratio: str) -> str:
    """Return the image size closest to a ``W:H`` aspect ratio."""
    width, height = (int(value) for value in aspect_ratio.split(':'))
    if width == height:
        return '1024x1024'
    return '1536x1024' if width > height else '1024x1536'
