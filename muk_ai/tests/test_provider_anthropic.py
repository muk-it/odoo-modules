from __future__ import annotations

from unittest.mock import patch

import requests

from odoo.exceptions import UserError
from odoo.tools import mute_logger

from odoo.addons.muk_ai.tests.common import json_response
from odoo.addons.muk_ai.tests.providers import (
    CASES,
    SYSTEM,
    TOOLS,
    USER,
    ProviderTestCase,
    anthropic_block,
    anthropic_stop,
    anthropic_text,
)

CALL = {'type': 'function_call', 'name': 't', 'arguments': '{"a": 1}', 'call_id': 'c1'}

OUTPUT = {'type': 'function_call_output', 'call_id': 'c1', 'output': {'ok': True}}

VOLATILE = {
    'role': 'user',
    'content': [{'type': 'input_text', 'text': '<ui_ctx/>'}],
    '_cache_volatile': True,
}

ANSWER = {'type': 'output_text', 'text': 'answer'}

ADAPTIVE = {'type': 'adaptive', 'display': 'summarized'}
BOUND = {**ADAPTIVE, 'block_binding': {'prefix_mismatch_behavior': 'drop_block'}}


class TestAnthropicProvider(ProviderTestCase):
    """Verify the Anthropic-only parts of the Messages wire: shape, cache, thinking."""

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _cache_marks(self, body: dict) -> list[tuple]:
        """Return where the request body places its ``cache_control`` breakpoints."""
        system = body.get('system')
        system = system if isinstance(system, list) else []
        blocks = [
            *((('system', index), block) for index, block in enumerate(system)),
            *(
                (('tools', index), tool)
                for index, tool in enumerate(body.get('tools') or [])
            ),
            *(
                (('messages', position, index), block)
                for position, message in enumerate(body['messages'])
                for index, block in enumerate(message['content'])
            ),
        ]
        return [place for place, block in blocks if 'cache_control' in block]

    def _thinking(self, index: int, text: str, signature: str = '') -> list[dict]:
        """Build the events of a streamed thinking block, signed when given one."""
        deltas = [{'type': 'thinking_delta', 'thinking': text}]
        if signature:
            deltas.append({'type': 'signature_delta', 'signature': signature})
        return anthropic_block(index, {'type': 'thinking', 'thinking': ''}, *deltas)

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_the_conversation_becomes_alternating_messages(self):
        _result, _deltas, sent = self._stream(
            'anthropic',
            CASES['anthropic'].text,
            model='open-model',
            inputs=[
                SYSTEM,
                {'role': 'system', 'content': 'stay polite'},
                USER,
                CALL,
                OUTPUT,
                {'role': 'user', 'content': 'next'},
            ],
            tools_schema=[*TOOLS, *TOOLS, {'name': 'y'}],
        )
        body = sent[0]['json']
        self.assertEqual(body['system'], 'be brief\n\nstay polite')
        self.assertEqual(
            body['messages'],
            [
                {'role': 'user', 'content': [{'type': 'text', 'text': 'hi'}]},
                {
                    'role': 'assistant',
                    'content': [
                        {'type': 'tool_use', 'id': 'c1', 'name': 't', 'input': {'a': 1}}
                    ],
                },
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'tool_result',
                            'tool_use_id': 'c1',
                            'content': '{"ok": true}',
                        },
                        {'type': 'text', 'text': 'next'},
                    ],
                },
            ],
        )
        self.assertEqual(
            [(tool['name'], tool['input_schema']) for tool in body['tools']],
            [
                ('x', TOOLS[0]['parameters']),
                ('y', {'type': 'object', 'properties': {}}),
            ],
        )

    def test_cache_breakpoints_sit_before_the_volatile_tail(self):
        for model, inputs, tools, marks in (
            (
                'claude-sonnet-5',
                [SYSTEM, USER, VOLATILE],
                TOOLS,
                [('system', 0), ('tools', 0), ('messages', 0, 0)],
            ),
            (
                'claude-sonnet-5',
                [USER, CALL, OUTPUT, VOLATILE],
                None,
                [('messages', 2, 0)],
            ),
            ('open-model', [SYSTEM, USER, VOLATILE], TOOLS, []),
        ):
            with self.subTest(model=model, marks=marks):
                _result, _deltas, sent = self._stream(
                    'anthropic',
                    CASES['anthropic'].text,
                    model=model,
                    inputs=inputs,
                    tools_schema=tools,
                )
                self.assertEqual(self._cache_marks(sent[0]['json']), marks)

    def test_signed_thinking_is_carried_in_order_as_private_state(self):
        first = {'type': 'thinking', 'thinking': 'first', 'signature': 'sig-1'}
        redacted = {'type': 'redacted_thinking', 'data': 'opaque'}
        search = {'type': 'server_tool_use', 'id': 'srv_1', 'name': 'web_search'}
        found = {'type': 'web_search_tool_result', 'tool_use_id': 'srv_1'}
        for label, events, carried in (
            (
                'signed',
                [
                    *self._thinking(0, 'first', 'sig-1'),
                    *anthropic_block(
                        1,
                        {**search, 'input': {}},
                        {'type': 'input_json_delta', 'partial_json': '{"query": "x"}'},
                    ),
                    *anthropic_block(2, found),
                    *anthropic_block(3, redacted),
                    *self._thinking(4, 'second', 'sig-2'),
                    *anthropic_text(5, 'answer'),
                ],
                [
                    {
                        'role': 'assistant',
                        'content': [ANSWER],
                        'provider_state': {
                            'anthropic': {
                                'blocks': [
                                    first,
                                    {**search, 'input': {'query': 'x'}},
                                    found,
                                    redacted,
                                    {
                                        **first,
                                        'thinking': 'second',
                                        'signature': 'sig-2',
                                    },
                                    {'type': 'text', 'text': 'answer'},
                                ]
                            }
                        },
                    }
                ],
            ),
            (
                'unsigned',
                [*self._thinking(0, 'unsigned'), *anthropic_text(1, 'answer')],
                [{'role': 'assistant', 'content': [ANSWER]}],
            ),
            (
                'omitted',
                [*self._thinking(0, '', 'sig-1'), *anthropic_text(1, 'answer')],
                [
                    {
                        'role': 'assistant',
                        'content': [ANSWER],
                        'provider_state': {
                            'anthropic': {
                                'blocks': [
                                    {**first, 'thinking': ''},
                                    {'type': 'text', 'text': 'answer'},
                                ]
                            }
                        },
                    }
                ],
            ),
            (
                'with a search the call stopped',
                [
                    *anthropic_block(
                        0,
                        {**search, 'input': {}},
                        {'type': 'input_json_delta', 'partial_json': '{"query": "x"}'},
                    ),
                    *anthropic_block(
                        1,
                        {'type': 'tool_use', 'id': 'toolu_1', 'name': 'do_x'},
                        {'type': 'input_json_delta', 'partial_json': '{}'},
                    ),
                ],
                [
                    {
                        'type': 'function_call',
                        'name': 'do_x',
                        'arguments': '{}',
                        'call_id': 'toolu_1',
                    }
                ],
            ),
            (
                'before a tool call',
                [
                    *self._thinking(0, 'first', 'sig-1'),
                    *anthropic_block(
                        1,
                        {'type': 'tool_use', 'id': 'toolu_1', 'name': 'do_x'},
                        {'type': 'input_json_delta', 'partial_json': '{"a": 1}'},
                    ),
                ],
                [
                    {
                        'role': 'assistant',
                        'content': [],
                        'provider_state': {'anthropic': {'blocks': [first]}},
                    },
                    {
                        'type': 'function_call',
                        'name': 'do_x',
                        'arguments': '{"a": 1}',
                        'call_id': 'toolu_1',
                    },
                ],
            ),
        ):
            with self.subTest(thinking=label):
                result, _deltas, _sent = self._stream(
                    'anthropic', [*events, *CASES['anthropic'].end]
                )
                self.assertEqual(result['carry_inputs'], carried)

    def test_the_sandbox_gets_the_chat_files_and_hands_back_its_own(self):
        attached = {
            'type': 'muk_ai_attachment',
            'attachment_id': 7,
            'filename': 'list.csv',
            'mimetype': 'text/csv',
            'strategy': 'inline_text',
            'inline_text': 'a,b',
            'data_b64': 'YSxi',
        }
        made = {
            'type': 'bash_code_execution_tool_result',
            'tool_use_id': 'srv_1',
            'content': {
                'type': 'bash_code_execution_result',
                'content': [{'type': 'bash_code_execution_output', 'file_id': 'out'}],
            },
        }
        content = json_response({})
        content._content = b'a;b'
        for label, uploaded, text in (
            (
                'uploaded',
                json_response({'id': 'up'}),
                '[clean.csv](data:text/csv;base64,YTti)',
            ),
            (
                'upload refused',
                json_response({}, 404),
                '[clean.csv](data:text/csv;base64,YTti)',
            ),
        ):
            with (
                self.subTest(upload=label),
                patch.object(
                    requests.Session,
                    'get',
                    side_effect=[json_response({'filename': 'clean.csv'}), content],
                ),
                patch.object(requests.Session, 'delete') as deleted,
            ):
                result, _deltas, sent = self._stream(
                    'anthropic',
                    uploaded,
                    [
                        *anthropic_block(
                            0, {'type': 'server_tool_use', 'id': 'srv_1', 'name': 'x'}
                        ),
                        *anthropic_block(1, made),
                        *CASES['anthropic'].end,
                    ],
                    inputs=[{'role': 'user', 'content': [attached]}],
                    enable_code_interpreter=True,
                )
            self.assertEqual(result['text'], text)
            self.assertEqual(
                sent[1]['json']['messages'][-1]['content'][-1]['type'],
                'container_upload' if label == 'uploaded' else 'text',
            )
            self.assertEqual(
                [call.args[0].rsplit('/', 1)[-1] for call in deleted.call_args_list],
                ['out', 'up'] if label == 'uploaded' else ['out'],
            )

    def test_text_after_a_server_tool_starts_a_new_paragraph(self):
        result, deltas, _sent = self._stream(
            'anthropic',
            [
                *anthropic_text(0, 'Searching now.'),
                *anthropic_block(
                    1,
                    {'type': 'server_tool_use', 'id': 'srv_1', 'name': 'web_search'},
                    {'type': 'input_json_delta', 'partial_json': '{"query": "x"}'},
                ),
                *anthropic_block(
                    2, {'type': 'web_search_tool_result', 'tool_use_id': 'srv_1'}
                ),
                *anthropic_text(3, 'Summary'),
                *anthropic_text(4, ' with a citation.'),
                *CASES['anthropic'].end,
            ],
        )
        text = 'Searching now.\n\nSummary with a citation.'
        self.assertEqual(result['text'], text)
        self.assertEqual(
            ''.join(data['delta'] for kind, data in deltas if kind == 'text'), text
        )

    def test_a_response_schema_answers_with_the_json_after_a_search_alone(self):
        result, _deltas, _sent = self._stream(
            'anthropic',
            [
                *anthropic_text(0, 'Searching now.'),
                *anthropic_block(1, {'type': 'web_search_tool_result'}),
                *anthropic_text(2, '{"value": 1}'),
                *CASES['anthropic'].end,
            ],
            model='claude-opus-5-6',
            text_schema={'name': 'field', 'schema': {'type': 'object'}},
        )
        self.assertEqual(result['text'].strip(), '{"value": 1}')

    def test_a_call_cut_at_the_token_cap_asks_for_smaller_calls(self):
        for stop, error in (
            ('max_tokens', 'output token limit'),
            ('tool_use', 'Malformed JSON'),
        ):
            with self.subTest(stop=stop):
                result, _deltas, _sent = self._stream(
                    'anthropic',
                    [
                        *anthropic_block(
                            0,
                            {'type': 'tool_use', 'id': 'c1', 'name': 'w', 'input': {}},
                            {'type': 'input_json_delta', 'partial_json': '{"html": "<'},
                        ),
                        anthropic_stop(stop),
                    ],
                )
                self.assertIn(error, result['tool_calls'][0]['_parse_error'])
                self.assertNotIn('Max Tokens', result['text'])

    def test_effort_and_a_response_schema_reach_the_models_that_take_them(self):
        schema = {'name': 'plan', 'schema': {'type': 'object'}}
        constrained = {'type': 'json_schema', 'schema': {'type': 'object'}}
        effort = {'effort': 'low', 'format': constrained}
        for model, thinking, output in (
            ('claude-opus-5', ADAPTIVE, effort),
            ('claude-fable-5-2', BOUND, effort),
            ('claude-opus-5-6', BOUND, effort),
            ('claude-sonnet-5-6', BOUND, effort),
            ('claude-haiku-5-5', BOUND, effort),
            ('claude-haiku-4-5', None, {'format': constrained}),
            ('open-model', None, None),
        ):
            with self.subTest(model=model):
                _result, _deltas, sent = self._stream(
                    'anthropic',
                    CASES['anthropic'].text,
                    model=model,
                    text_schema=schema,
                    reasoning_effort='low',
                )
                self.assertEqual(sent[0]['json'].get('thinking'), thinking)
                self.assertEqual(sent[0]['json'].get('output_config'), output)

    @mute_logger('odoo.addons.muk_ai.providers.base')
    def test_a_rejection_the_retry_cannot_resolve_raises(self):
        rejected = {'error': {'message': 'This model does not support thinking.'}}
        with (
            self._wire(
                json_response(rejected, 400), json_response(rejected, 400)
            ) as sent,
            self.assertRaisesRegex(UserError, 'does not support thinking'),
        ):
            self.providers['anthropic']._request_responses(
                inputs=[USER],
                model='claude-opus-4-8',
                reasoning_effort='low',
                on_delta=lambda kind, data: None,
            )
        self.assertEqual(
            [
                (record['json'].get('thinking'), record['json'].get('output_config'))
                for record in sent
            ],
            [(ADAPTIVE, {'effort': 'low'}), (ADAPTIVE, None)],
        )
