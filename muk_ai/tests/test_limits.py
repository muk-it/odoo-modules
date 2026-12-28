from __future__ import annotations

import base64
import io
import json
from contextlib import AbstractContextManager
from unittest.mock import MagicMock, patch

from PIL import Image

from odoo import models
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.muk_ai.tests.common import AITestCommon
from odoo.addons.muk_ai.tools import (
    TOOL_VISION_MAX_B64_CHARS,
    TOOL_VISION_MAX_IMAGES,
)


def _tiny_png_b64() -> str:
    """Return a 1x1 PNG image encoded as base64 ASCII text."""
    buffer = io.BytesIO()
    Image.new('RGB', (1, 1), (0, 128, 255)).save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode('ascii')


PNG_B64 = _tiny_png_b64()


@tagged('post_install', '-at_install', 'muk_ai')
class TestSessionLimits(AITestCommon):
    """Verify tool-output bounding, vision caps, and turn cost accounting."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.cost_model = cls.env['muk_ai.model'].create(
            {
                'name': 'Limits',
                'provider_id': cls.provider.id,
                'technical_name': 'test-limits-model',
                'context_window': 400000,
                'input_rate': 100000.0,
                'output_rate': 200000.0,
                'cache_read_rate': 0.0,
                'currency': 'EUR',
            }
        )
        cls.provider.default_chat_model_id = cls.cost_model

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _session(self, name: str = 'limits') -> models.Model:
        """Create a session priced by the test cost model."""
        return self.env['muk_ai.session'].create({'name': name, 'agent_id': False})

    def _text_payload(
        self, text: str = 'done', input_tokens: int = 3, output_tokens: int = 1
    ) -> dict:
        """Build a provider payload emitting plain assistant text."""
        return {
            'text': text,
            'tool_calls': [],
            'carry_inputs': [
                {
                    'type': 'message',
                    'content': [{'type': 'output_text', 'text': text}],
                }
            ],
            'usage': {'input_tokens': input_tokens, 'output_tokens': output_tokens},
        }

    def _tool_payload(
        self,
        name: str = 'list_modules',
        call_id: str = 'limits_c1',
        input_tokens: int = 4,
        output_tokens: int = 2,
    ) -> dict:
        """Build a provider payload emitting a single tool call."""
        return {
            'text': '',
            'tool_calls': [{'call_id': call_id, 'name': name, 'arguments': {}}],
            'carry_inputs': [
                {
                    'type': 'function_call',
                    'name': name,
                    'arguments': '{}',
                    'call_id': call_id,
                }
            ],
            'usage': {'input_tokens': input_tokens, 'output_tokens': output_tokens},
        }

    def _mock_tool_call(self, result: str) -> AbstractContextManager[MagicMock]:
        """Patch server tool execution to return a fixed result payload."""

        def fake(self_arg, name, arguments, env, enforce_scope=None):
            return result, {}

        return patch.object(
            type(self.env['muk_mcp.tool']),
            '_call',
            autospec=True,
            side_effect=fake,
        )

    def _image_specs(self, count: int) -> list[dict]:
        """Build ``count`` distinct tool image specs sharing the same payload."""
        return [
            {'data': PNG_B64, 'mimetype': 'image/png', 'name': f'shot{index}'}
            for index in range(count)
        ]

    def _calls_payload(self, *calls: tuple[str, dict, str]) -> dict:
        """Build a provider payload emitting one tool call per name, arguments and id."""
        return {
            **self._tool_payload(),
            'tool_calls': [
                {'call_id': call_id, 'name': name, 'arguments': arguments}
                for name, arguments, call_id in calls
            ],
            'carry_inputs': [
                {
                    'type': 'function_call',
                    'name': name,
                    'arguments': json.dumps(arguments),
                    'call_id': call_id,
                }
                for name, arguments, call_id in calls
            ],
        }

    def _run(self, result: str, *rounds: list[tuple]) -> dict[str, str]:
        """Play rounds of tool calls answered with ``result``.

        :return: per call id, the output the model was sent
        """
        session = self._session()
        payloads = [self._calls_payload(*calls) for calls in rounds]
        with (
            self._mock_tool_call(result),
            self._mock_responses([*payloads, self._text_payload()]),
        ):
            session.start('read everything')
        self.assertEqual(session.state, 'done')
        return {
            item['call_id']: item['output']
            for item in session.conversation
            if item.get('type') == 'function_call_output'
        }

    # ----------------------------------------------------------
    # Tests: tool output bounding
    # ----------------------------------------------------------

    def test_a_long_result_reaches_the_model_as_a_preview_it_can_read_on(self):
        needle = json.dumps('Müller')[1:-1]
        text = f'{"x" * 60000}{needle}{"y" * 60000}'
        reads = (
            (
                {'call_id': 'c1', 'search': 'müller'},
                f'[characters 60000-85000 of 120011]\n{needle}{"y" * 24989}',
            ),
            (
                {'call_id': 'c1', 'offset': 120001},
                f'[characters 120001-120011 of 120011]\n{"y" * 10}',
            ),
            (
                {'call_id': 'c1', 'offset': 60001, 'search': 'müller'},
                'does not occur from 60001 on',
            ),
            ({'call_id': 'other'}, 'No tool result is stored'),
        )
        outputs = self._run(
            text,
            [('list_modules', {}, 'c1')],
            [
                ('read_tool_result', arguments, f'r{index}')
                for index, (arguments, _expected) in enumerate(reads)
            ],
        )
        self.assertLess(len(outputs['c1']), 5000)
        self.assertIn('call_id "c1"', outputs['c1'])
        for index, (arguments, expected) in enumerate(reads):
            with self.subTest(arguments):
                self.assertIn(expected, outputs[f'r{index}'])

    def test_a_result_fetched_while_loading_its_tool_can_be_read_on(self):
        load = {'names': ['list_modules'], 'call': {'name': 'list_modules'}}
        for size, call_id in ((20000, 'c1'), (60000, 'c1__list_modules')):
            with self.subTest(size=size):
                outputs = self._run(
                    f'{"x" * size}needle',
                    [('tool_load', load, 'c1')],
                    [
                        (
                            'read_tool_result',
                            {'call_id': call_id, 'search': 'needle'},
                            'r',
                        )
                    ],
                )
                self.assertEqual(
                    f'call_id \\"{call_id}\\"' in outputs['c1'], size > 50000
                )
                self.assertRegex(outputs['r'], r'^\[characters .*\]\nneedle')

    def test_the_results_of_one_round_share_a_budget(self):
        names = [f'c{index}' for index in range(6)]
        outputs = self._run('x' * 45000, [('list_modules', {}, name) for name in names])
        self.assertEqual(
            [len(outputs[name]) == 45000 for name in names], [True] * 4 + [False] * 2
        )

    def test_a_long_turn_makes_room_by_shortening_its_tool_results(self):
        self.cost_model.context_window = 50000
        names = [f'c{index}' for index in range(5)]
        outputs = self._run('x' * 24000, *([('list_modules', {}, n)] for n in names))
        self.assertEqual(
            [len(outputs[name]) > 5000 for name in names],
            [False, False, False, True, True],
        )

    def test_a_request_refused_as_too_long_is_retried_smaller(self):
        refused = UserError('failed: (code: context_length_exceeded)')
        question = {
            'role': 'user',
            'content': [{'type': 'input_text', 'text': 'q' * 9000}],
        }
        answer = {
            'type': 'message',
            'role': 'assistant',
            'content': [{'type': 'output_text', 'text': 'a' * 9000}],
        }
        chat = [question, answer] * 12
        research = [
            question,
            *self._calls_payload(('list_modules', {}, 'c1'))['carry_inputs'],
            {'type': 'function_call_output', 'call_id': 'c1', 'output': 'x' * 200000},
        ]
        done = self._text_payload()
        for label, conversation, answers, state in (
            ('shortened', research, [refused, done], 'done'),
            ('summarized', chat, [refused, self._text_payload('sum'), done], 'done'),
            ('given up', [*chat, *research], [refused] * 4, 'error'),
            ('nothing to shorten', [], [refused], 'error'),
            ('another error', research, [UserError('failed: invalid key')], 'error'),
        ):
            with self.subTest(label):
                session = self._session()
                session.write({'state': 'error', 'conversation': conversation})
                with self._mock_responses(answers) as requests:
                    session.send_message('go on')
                self.assertEqual(
                    (session.state, requests.call_count), (state, len(answers))
                )

    # ----------------------------------------------------------
    # Tests: tool vision limits
    # ----------------------------------------------------------

    def test_oversized_tool_image_is_dropped(self):
        session = self._session()
        spec = {
            'data': 'A' * (TOOL_VISION_MAX_B64_CHARS + 1),
            'mimetype': 'image/png',
            'name': 'huge.png',
        }
        self.assertFalse(session._persist_tool_file_spec(spec))

    def test_data_url_prefix_is_stripped_before_storing(self):
        session = self._session()
        spec = {
            'data': f'data:image/png;base64,{PNG_B64}',
            'mimetype': 'image/png',
            'name': 'tiny.png',
        }
        attachment = session._persist_tool_file_spec(spec)
        self.assertEqual(attachment.raw, base64.b64decode(PNG_B64))
        self.assertEqual(attachment.mimetype, 'image/png')
        self.assertEqual(attachment.res_model, 'muk_ai.session')
        self.assertEqual(attachment.res_id, session.id)

    def test_tool_vision_keeps_only_the_first_images(self):
        session = self._session()
        specs = self._image_specs(TOOL_VISION_MAX_IMAGES + 2)
        attachments, cleaned, _vision = session._extract_tool_vision(
            {'text': 'shots', 'images': specs}
        )
        self.assertEqual(len(attachments), TOOL_VISION_MAX_IMAGES)
        self.assertEqual(
            set(attachments.mapped('name')),
            {spec['name'] for spec in specs[:TOOL_VISION_MAX_IMAGES]},
        )
        self.assertNotIn('images', cleaned)
        self.assertEqual(
            cleaned['text'].split('\n'),
            [
                'shots',
                *(
                    f'Stored file {file.name}: odoo://attachment/{file.id}'
                    for file in attachments
                ),
            ],
        )

    # ----------------------------------------------------------
    # Tests: cost notice and cost errors
    # ----------------------------------------------------------

    def test_cost_notice_warns_once_the_spend_crosses_the_ratio(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'muk_ai.turn_cost_limit', '1.0'
        )
        session = self._session()
        session.turn_cost_spent = 0.9
        notice = session._round_limit_notice(None)
        self.assertIsNotNone(notice)
        text = notice['content'][0]['text']
        self.assertIn('0.10 EUR of the 1.00 EUR turn cost budget remain', text)
        self.assertNotIn('tool round(s) remain', text)

    def test_cost_notice_stays_silent_below_the_ratio(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'muk_ai.turn_cost_limit', '1.0'
        )
        session = self._session()
        session.turn_cost_spent = 0.5
        self.assertIsNone(session._round_limit_notice(None))

    def test_cost_error_renders_the_model_currency(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'muk_ai.turn_cost_limit', '1.5'
        )
        session = self._session()
        session.turn_cost_spent = 1.5
        self.assertIn('1.50 EUR', session._cost_limit_message())

    def test_cost_error_falls_back_to_usd_without_a_model(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'muk_ai.turn_cost_limit', '2.0'
        )
        self._clear_default_models()
        session = self._session()
        session.turn_cost_spent = 2.0
        self.assertIn('2.00 USD', session._cost_limit_message())

    # ----------------------------------------------------------
    # Tests: turn cost accrual
    # ----------------------------------------------------------

    def test_turn_cost_spent_accrues_on_every_round(self):
        session = self._session('accrual')
        session.write(
            {
                'state': 'running',
                'conversation': [
                    {'role': 'user', 'content': [{'type': 'input_text', 'text': 'go'}]}
                ],
            }
        )
        with (
            self._mock_responses([self._tool_payload(), self._text_payload()]),
            self._mock_tool_call('{}'),
        ):
            session._run_iterations()
        self.assertEqual(session.state, 'done')
        self.assertAlmostEqual(session.turn_cost_spent, 1.3, places=6)
        self.assertAlmostEqual(session.total_cost, 1.3, places=6)
        self.assertAlmostEqual(session.turn_usage['cost'], 1.3, places=6)
        self.assertEqual(session.turn_usage['iterations'], 2)

    def test_turn_cost_spent_resets_when_a_paused_turn_resumes(self):
        session = self._session('resume')
        session.write(
            {
                'state': 'waiting',
                'turn_cost_spent': 7.0,
                'turn_usage': {'cost': 7.0, 'iterations': 1},
                'conversation': [
                    {'role': 'user', 'content': [{'type': 'input_text', 'text': 'go'}]}
                ],
            }
        )
        with self._mock_responses(
            [self._text_payload('resumed', input_tokens=10, output_tokens=5)]
        ):
            session._resume_turn([])
        self.assertEqual(session.state, 'done')
        self.assertAlmostEqual(session.turn_cost_spent, 2.0, places=6)
        self.assertAlmostEqual(session.turn_usage['cost'], 9.0, places=6)
        self.assertEqual(session.turn_usage['iterations'], 2)

    # ----------------------------------------------------------
    # Tests: attachment size limit
    # ----------------------------------------------------------

    def test_upload_size_limit_follows_the_config_parameter(self):
        attachment_model = self.env['ir.attachment']
        self.env['ir.config_parameter'].sudo().set_param(
            'web.max_file_upload_size', '1024'
        )
        self.assertEqual(attachment_model._ai_max_size_bytes(), 1024)
        accepted = attachment_model._ai_create_from_upload(
            'ok.txt',
            'text/plain',
            base64.b64encode(b'a' * 1024).decode('ascii'),
        )
        self.assertEqual(accepted.file_size, 1024)
        with self.assertRaises(UserError):
            attachment_model._ai_create_from_upload(
                'big.txt',
                'text/plain',
                base64.b64encode(b'a' * 1025).decode('ascii'),
            )
