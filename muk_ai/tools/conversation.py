from __future__ import annotations

from odoo.addons.muk_ai.tools.call import READ_RESULT_TOOL

OUTPUT_PREVIEW_CHARS = 4000
OUTPUT_WHOLE_CHARS = 8000


def is_output(item) -> bool:
    """Return whether a conversation item is a tool output."""
    return isinstance(item, dict) and item.get('type') == 'function_call_output'


def text_tokens(text: str) -> int:
    """Estimate the token count of a text, rather too high than too low."""
    return len(text.encode(errors='replace')) // 3


def estimate_tokens(entry) -> int:
    """Roughly estimate the token count of a conversation entry."""
    if not isinstance(entry, dict):
        return 0
    content = entry.get('content')
    if isinstance(content, str):
        texts = [content]
    else:
        texts = [
            block.get('text') or block.get('arguments') or ''
            for block in content or []
            if isinstance(block, dict)
        ]
    texts += [entry.get(key) for key in ('arguments', 'output', 'text')]
    return sum(text_tokens(text) for text in texts if isinstance(text, str))


def answered_length(conversation: list) -> int:
    """Return how many leading entries end with the last one the model wrote."""
    return max(
        (
            index
            for index, item in enumerate(conversation, 1)
            if isinstance(item, dict)
            and (item.get('type') == 'function_call' or item.get('role') == 'assistant')
        ),
        default=0,
    )


def shorten_output(item: dict) -> dict:
    """Return a tool output cut to a preview that names how to read the rest."""
    text = item['output']
    return {
        **item,
        'output': (
            f'[INCOMPLETE: only the first {OUTPUT_PREVIEW_CHARS} of {len(text)} '
            'characters follow. What you need may be in the rest: call '
            f'{READ_RESULT_TOOL["name"]} with call_id "{item["call_id"]}" to search '
            'or page through it, or repeat the call with a narrower filter, fewer '
            f'fields or a limit.]\n\n{text[:OUTPUT_PREVIEW_CHARS]}'
        ),
    }


def is_shortened(item) -> bool:
    """Return whether a conversation item is a tool output cut to a preview."""
    return is_output(item) and READ_RESULT_TOOL['name'] in item['output']


def shorten_outputs(conversation: list, budget: int) -> list:
    """Shorten long tool outputs until the conversation fits ``budget`` tokens.

    The longest go first; those the model has not answered yet only when the
    others do not suffice.
    """
    shortened = list(conversation)
    size = sum(map(estimate_tokens, conversation))
    answered = answered_length(conversation)
    long = [
        index
        for index, item in enumerate(conversation)
        if is_output(item) and len(item['output']) > OUTPUT_WHOLE_CHARS
    ]
    long.sort(key=lambda i: (i >= answered, -len(conversation[i]['output'])))
    for index in long:
        if size <= budget:
            break
        item = conversation[index]
        shortened[index] = shorten_output(item)
        size += estimate_tokens(shortened[index]) - estimate_tokens(item)
    return shortened
