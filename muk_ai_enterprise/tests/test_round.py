from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from odoo import Command, fields, models
from odoo.exceptions import UserError

from odoo.addons.muk_ai.tests.common import text_payload, tool_payload
from odoo.addons.muk_ai_enterprise.models import session as session_module
from odoo.addons.muk_ai_enterprise.tests.common import EnterpriseAICommon

TEXT = {'type': 'text', 'text': 'hello'}


class TestRound(EnterpriseAICommon):
    """Verify the agents of Odoo AI run their rounds in the workers of MuK AI."""

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    @classmethod
    def setUpClass(cls) -> None:
        """Give every agent the tool without loading a skill first."""
        super().setUpClass()
        tool_id = cls.tool.id
        cls.startClassPatcher(
            patch.object(
                cls.registry['ai.agent'],
                '_get_default_tools',
                lambda agent: agent.env['ir.actions.server'].browse(tool_id),
            )
        )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    def _ask(self, user: models.BaseModel | None = None) -> models.BaseModel:
        """Start a chat with the agent as a user and send it a message."""
        env = self.env(
            user=user or self.user,
            context={'active_company_ids': self.env.company.ids},
        )
        session = (
            env['ai.session']
            .sudo()
            .create(
                {
                    'agent_id': self.agent.id,
                    'channel_id': env['ai.agent']
                    .browse(self.agent.id)
                    .sudo()
                    ._create_ai_chat_channel('Chat')
                    .id,
                }
            )
        )
        session._submit_agent_request([TEXT])
        return session

    def _work(self, *payloads) -> list[dict]:
        """Run a worker cron once against the given provider rounds."""
        self.env.flush_all()
        with self._mock_responses(list(payloads)) as requests:
            self.env['muk_ai.session']._cron_run_pending_sessions()
        self.env.invalidate_all()
        return requests

    def _bodies(self, session: models.BaseModel) -> str:
        """Return the messages of the chat of a session, oldest first."""
        messages = session.channel_id.message_ids.sorted('id')
        return ' '.join(str(body) for body in messages.mapped('body'))

    # ----------------------------------------------------------
    # Tests
    # ----------------------------------------------------------

    def test_a_round_waits_for_a_worker_which_runs_every_round_of_the_turn(self):
        session = self._ask()
        self.assertEqual(session.loop_state, 'waiting_model')
        requests = self._work(
            tool_payload(('test_greet', {'name': 'Ada'})),
            text_payload('Ada was greeted.'),
        )
        self.assertEqual(session.loop_state, 'ready')
        self.assertIn('Ada was greeted.', self._bodies(session))
        self.assertIn(
            {
                'type': 'function_call_output',
                'call_id': 'call_1',
                'output': 'hello Ada',
            },
            requests[1]['inputs'],
        )
        charges = self._charges()
        self.assertEqual(len(charges), 2)
        self.assertEqual(charges.user_id, self.user)
        self.assertEqual(
            charges.mapped(lambda charge: (charge.res_model, charge.res_id)),
            [('ai.agent', self.agent.id)] * 2,
        )

    def test_a_later_turn_replays_what_the_provider_carried(self):
        session = self._ask()
        payload = text_payload('First answer.')
        self._work(payload)
        session._submit_agent_request([TEXT])
        requests = self._work(text_payload('Second answer.'))
        self.assertEqual(requests[0]['inputs'][2:3], payload['carry_inputs'])

    def test_a_failed_request_tells_only_internal_users_why(self):
        portal = self.env['res.users'].create(
            {
                'name': 'Portal',
                'login': 'odoo_ai_portal',
                'group_ids': [Command.set(self.env.ref('base.group_portal').ids)],
            }
        )
        for user, shown in ((self.user, True), (portal, False)):
            with self.subTest(user=user.login):
                session = self._ask(user)
                self._work(UserError('The secret account is suspended'))
                self.assertEqual(session.loop_state, 'ready')
                self.assertEqual(
                    'secret account' in self._bodies(session),
                    shown,
                )

    def test_a_round_whose_worker_died_fails_without_another_request(self):
        session = self._ask()
        session.muk_ai_claimed_at = fields.Datetime.now()
        self.assertEqual(self._work(), [])
        self.assertEqual(session.loop_state, 'ready')
        self.assertIn('worker of this request stopped', self._bodies(session))

    def test_a_round_that_cannot_continue_ends_its_turn_and_no_other(self):
        parent = self._ask()
        broken = parent.create(
            {'parent_session_id': parent.id, 'agent_id': self.agent.id}
        )
        broken._submit_agent_request([TEXT])
        parent.write({'loop_state': 'waiting_child', 'pending_tool_call': {'index': 0}})
        other = self._ask()
        process = self.registry['ai.session']._process_completion_result

        def fail(session: models.BaseModel, result: dict | bool) -> None:
            """Fail to continue the broken session."""
            if session.id == broken.id:
                raise UserError('The tool is gone')
            process(session, result)

        with (
            patch.object(
                self.registry['ai.session'], '_process_completion_result', fail
            ),
            self.assertLogs('odoo.addons.muk_ai_enterprise', 'ERROR'),
        ):
            self._work(text_payload('Lost.'), text_payload('Served.'))
        self.assertEqual((parent | broken | other).mapped('loop_state'), ['ready'] * 3)
        self.assertIn('The tool is gone', self._bodies(parent))
        self.assertIn('Served.', self._bodies(other))

    def test_a_tool_call_cut_short_is_not_run(self):
        session = self._ask()
        payload = tool_payload(('test_greet', {}))
        payload['tool_calls'][0]['_parse_error'] = 'The call was cut off'
        self.assertEqual(len(self._work(payload)), 1)
        self.assertEqual(session.loop_state, 'ready')
        self.assertIn('The call was cut off', self._bodies(session))

    def test_a_round_held_by_another_worker_is_left_alone(self):
        session = self._ask()
        with self._hold_lock(session._round_lock_key()):
            self.assertEqual(self._work(), [])
        self.assertEqual(session.loop_state, 'waiting_model')

    def test_a_round_runs_once_the_request_that_queued_it_answered(self):
        request = SimpleNamespace(muk_ai_dispatch_ids=(7,))
        with (
            patch.object(session_module, 'request', request),
            patch.object(
                self.registry['muk_ai.session'], '_dispatch_inline', lambda self: True
            ),
        ):
            session = self._ask()
        self.assertEqual(sorted(request.muk_ai_dispatch_ids), [0, 7])
        self.env.flush_all()
        with self._mock_responses([text_payload('Inline answer.')]):
            self.env['ir.http']._run_queued_turns(self.env.cr.dbname, (0,))
        self.env.invalidate_all()
        self.assertIn('Inline answer.', self._bodies(session))

    def test_the_chat_is_named_by_a_round_of_its_own(self):
        session = self._ask()
        title = session.create({'parent_session_id': session.id})
        title._save_and_submit_request(
            {
                'messages': [{'role': 'user', 'content': [TEXT]}],
                'instructions': 'Name it.',
                'tools': [],
                'usage': 'channel_name',
            },
            callback_type='channel_name',
            request_round=1,
            request_round_limit=1,
            state={},
        )
        self._work(text_payload('Hello.'), text_payload('A greeting'))
        self.assertEqual(session.channel_id.name, 'A greeting')
        self.assertFalse(title.exists())
        self.assertIn('Hello.', self._bodies(session))

    def test_a_chat_deleted_during_its_round_is_dropped(self):
        session = self._ask()

        def delete(request: dict) -> dict:
            """Delete the chat while the provider answers."""
            session.channel_id.unlink()
            return text_payload()

        self._work(delete)
        self.assertFalse(session.exists())
