from __future__ import annotations

from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError

from odoo.addons.ai.utils.ai_citation import apply_web_citations
from odoo.addons.muk_ai.providers.openai import OpenAIProvider
from odoo.addons.muk_ai.tests.common import PNG_1x1, text_payload, tool_payload
from odoo.addons.muk_ai_enterprise.tests.common import EnterpriseAICommon
from odoo.addons.muk_ai_enterprise.tools.protocol import CITE_LINKS

TEXT = {'type': 'text', 'text': 'draw a chair'}
PNG = {'type': 'inline_data', 'mimetype': 'image/png', 'data': PNG_1x1}


class TestComplete(EnterpriseAICommon):
    """Verify the one-shot requests of Odoo AI run on the providers of MuK AI."""

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _respond(self, message: list, **options) -> list:
        """Ask Odoo AI for a direct response as the test user."""
        session = self.env(user=self.user)['ai.session']
        return session._get_direct_response('Be brief.', message, **options)

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_a_direct_response_runs_its_tools_and_books_its_rounds(self):
        with self._mock_responses(
            [
                tool_payload(('test_greet', {'name': 'Ada'})),
                text_payload('Greeted.'),
            ]
        ) as requests:
            answer = self._respond([TEXT], tools=self.tool)
        self.assertEqual(answer, [{'type': 'text', 'text': 'Greeted.'}])
        first, second = requests
        self.assertEqual(first['model'], 'test-chat')
        self.assertEqual(
            first['inputs'],
            [
                {'role': 'system', 'content': 'Be brief.'},
                {
                    'role': 'user',
                    'content': [{'type': 'input_text', 'text': 'draw a chair'}],
                },
            ],
        )
        [schema] = first['tools_schema']
        self.assertEqual(schema['name'], 'test_greet')
        self.assertEqual(schema['parameters']['required'], ['name'])
        self.assertEqual(
            second['inputs'][2:],
            [
                {
                    'type': 'function_call',
                    'name': 'test_greet',
                    'arguments': '{"name": "Ada"}',
                    'call_id': 'call_1',
                },
                {
                    'type': 'function_call_output',
                    'call_id': 'call_1',
                    'output': 'hello Ada',
                },
            ],
        )
        self.assertEqual(self._charges().user_id, self.user)
        self.assertEqual(len(self._charges()), 2)

    def test_the_options_of_a_request_reach_the_provider(self):
        schema = {'type': 'object', 'properties': {}}
        for options, expected in (
            ({}, {'text_schema': None, 'enable_web_search': False}),
            (
                {'schema': schema},
                {'text_schema': {'name': 'response', 'schema': schema}},
            ),
            ({'web_grounding': True}, {'enable_web_search': True}),
            ({'boost_reasoning': True}, {'reasoning_effort': 'high'}),
            ({'usage': 'channel_name'}, {'reasoning_effort': 'low'}),
        ):
            with (
                self.subTest(options=options),
                self._mock_responses([text_payload('{}')]) as requests,
            ):
                self._respond([TEXT], **options)
                self.assertEqual({key: requests[0][key] for key in expected}, expected)

    def test_files_and_images_are_sent_as_attachments(self):
        image = {**PNG, 'metadata': {'image_path': '/web/image/1'}}
        pdf = {'type': 'inline_data', 'mimetype': 'application/pdf', 'data': 'JVBE'}
        with self._mock_responses([text_payload()]) as requests:
            self._respond([TEXT, image, pdf])
        content = requests[0]['inputs'][1]['content']
        self.assertEqual(
            [(block['type'], block.get('strategy')) for block in content],
            [
                ('input_text', None),
                ('input_text', None),
                ('muk_ai_attachment', 'image'),
                ('muk_ai_attachment', 'file'),
            ],
        )
        self.assertIn('/web/image/1', content[1]['text'])

    def test_an_image_is_rendered_by_the_image_model(self):
        rendered = {
            'data_b64': PNG_1x1,
            'mimetype': 'image/png',
            'revised_prompt': '',
            'usage': {'images': 1},
        }
        for ratio, size in (
            ('1:1', '1024x1024'),
            ('16:9', '1536x1024'),
            ('3:4', '1024x1536'),
        ):
            with (
                self.subTest(ratio=ratio),
                patch.object(
                    OpenAIProvider, 'generate_image', return_value=rendered
                ) as generate,
            ):
                answer = self._respond(
                    [TEXT, PNG], image_generation=True, aspect_ratio=ratio
                )
            self.assertEqual(answer, [PNG])
            model, prompt, options, references = generate.call_args.args
            self.assertEqual((model, options), ('test-image', {'size': size}))
            self.assertIn('draw a chair', prompt)
            self.assertEqual(references[0]['data_b64'], PNG_1x1)
        self.assertEqual(self._charges().mapped('amount'), [1.0, 1.0, 1.0])

    def test_a_request_nothing_can_serve_is_refused(self):
        self.provider.default_chat_model_id = False
        (self.provider_anthropic | self.provider_google).active = False
        with self._mock_responses([]), self.assertRaisesRegex(UserError, 'Providers'):
            self._respond([TEXT])

    def test_a_web_search_needs_a_provider_that_searches(self):
        with (
            patch.object(OpenAIProvider, 'supports_web_search', False),
            self._mock_responses([]),
            self.assertRaisesRegex(UserError, 'search the web'),
        ):
            self.provider.invalidate_recordset(['supports_web_search'])
            self._respond([TEXT], usage='web_search', web_grounding=True)

    def test_the_links_of_a_web_search_become_sources_of_odoo_ai(self):
        answer = text_payload(
            'Founded in 2005 ([odoo.com](https://www.odoo.com/about)), see '
            '[the story](https://example.com/a).'
        )
        with self._mock_responses([answer]) as requests:
            [part] = self._respond(
                [TEXT],
                usage='web_search',
                web_grounding=True,
                resolve_web_sources=False,
            )
        self.assertIn(CITE_LINKS, requests[0]['inputs'][0]['content'])
        self.assertEqual(
            [source['url'] for source in part['sources'].values()],
            ['https://www.odoo.com/about', 'https://example.com/a'],
        )
        cited = apply_web_citations(part['text'], part['sources'])
        self.assertRegex(cited, r'Founded in 2005 <a href=.*>odoo</a>')
        self.assertIn('the story <a', cited)
        self.assertNotIn('WEB_SOURCE', cited)

    def test_a_spent_budget_stops_odoo_ai(self):
        self._set_params({'muk_ai.user_monthly_budget': 0.000001})
        with self._mock_responses([text_payload()]):
            self._respond([TEXT])
        with self._mock_responses([]), self.assertRaisesRegex(UserError, 'budget'):
            self._respond([TEXT])

    def test_an_ai_action_runs_its_tools_on_its_record(self):
        partner = self.env['res.partner'].create({'name': 'Ada'})
        action = self.env['ir.actions.server'].create(
            {
                'name': 'Greet with AI',
                'model_id': self.env['ir.model']._get_id('res.partner'),
                'state': 'ai',
                'ai_action_prompt': '<p>Greet</p>',
                'ai_tool_ids': [Command.set(self.tool.ids)],
            }
        )
        with self._mock_responses(
            [tool_payload(('test_greet', {'name': 'Ada'})), text_payload('Done')]
        ) as requests:
            action.with_context(active_model='res.partner', active_id=partner.id).run()
        prompt = requests[0]['inputs'][1]['content'][0]['text']
        self.assertIn(f'{{"model": "res.partner", "id": {partner.id}}}', prompt)
        self.assertEqual(requests[1]['inputs'][-1]['output'], 'hello Ada')
