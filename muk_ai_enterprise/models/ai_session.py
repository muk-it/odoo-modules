from __future__ import annotations

import logging
import time
import uuid

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError
from odoo.http.retrying import retrying

from odoo.addons.muk_ai.tools.conversation import short_error_reason
from odoo.addons.muk_ai.tools.runtime import (
    DISPATCH_MAX_TURNS,
    advisory_unlock,
    commit_safe,
    try_advisory_lock,
)
from odoo.addons.muk_ai_enterprise.tools.protocol import (
    CITE_LINKS,
    attachment_block,
    image_size,
    parts_text,
    to_inputs,
    to_message,
    to_tools,
)

_logger = logging.getLogger(__name__)


class AISession(models.Model):
    """Answer the requests of Odoo AI with the providers of MuK AI."""

    _inherit = 'ai.session'

    # ----------------------------------------------------------
    # Fields
    # ----------------------------------------------------------

    muk_ai_claimed_at = fields.Datetime(
        string='Worker Claimed At',
        readonly=True,
        copy=False,
    )

    # ----------------------------------------------------------
    # Helper
    # ----------------------------------------------------------

    @api.model
    def _resolve_ai_model(self, modality: str) -> models.BaseModel:
        """Return the model serving the modality, the budget of the user checked.

        :raise UserError: when no provider serves it or the budget is spent
        """
        model = self.env['muk_ai.model'].sudo()._default_for(modality)
        if not model:
            raise UserError(
                self.env._(
                    'No MuK AI provider serves this request. Set an API key and '
                    'default models under MuK AI > Configuration > Providers.'
                )
            )
        self.env['muk_ai.usage']._check_budget(currency=model.currency)
        return model

    @api.model
    def _charge_round(
        self, model: models.BaseModel, usage: dict, record: models.BaseModel | None
    ) -> None:
        """Book the cost of a request to the user who made it."""
        self.env['muk_ai.usage']._charge(model, usage, 'odoo_ai', record=record)

    @api.model
    def _complete(self, payload: dict, record: models.BaseModel | None = None) -> dict:
        """Answer a request of Odoo AI and book its cost.

        :param record: the record the cost is booked on
        :return: the assistant message
        :raise UserError: when the request needs a web search no provider serves
        """
        if payload.get('image_generation'):
            return self._complete_image(payload, record)
        model = self._resolve_ai_model('chat')
        provider = model.provider_id
        usage = payload.get('usage') or ''
        grounding = bool(payload.get('web_grounding')) and provider.supports_web_search
        searching = usage == 'web_search'
        if searching and not grounding:
            raise UserError(
                self.env._('%s cannot search the web.', provider.display_name)
            )
        instructions = payload['instructions']
        if searching:
            instructions = f'{instructions}\n{CITE_LINKS}'
        schema = payload.get('schema')
        effort = 'high' if payload.get('boost_reasoning') else None
        result = provider._request_responses(
            inputs=to_inputs(payload['messages'], instructions),
            tools_schema=to_tools(payload.get('tools')),
            text_schema={'name': 'response', 'schema': schema} if schema else None,
            model=model.technical_name,
            enable_web_search=grounding,
            cache_key=f'ai.session:{usage}:{self.env.uid}',
            reasoning_effort='low' if usage == 'channel_name' else effort,
        )
        self._charge_round(model, result['usage'], record)
        return to_message(result, cited=searching)

    @api.model
    def _complete_image(
        self, payload: dict, record: models.BaseModel | None = None
    ) -> dict:
        """Render the image a request of Odoo AI asks for and book its cost."""
        model = self._resolve_ai_model('image')
        parts = payload['messages'][-1]['content']
        image = model.provider_id._get_client().generate_image(
            model.technical_name,
            f'{payload["instructions"]}\n\n{parts_text(parts)}',
            {'size': image_size(payload.get('aspect_ratio') or '1:1')},
            [attachment_block(part) for part in parts if part['type'] == 'inline_data'],
        )
        self._charge_round(model, image['usage'], record)
        return {
            'role': 'assistant',
            'content': [
                {
                    'type': 'inline_data',
                    'data': image['data_b64'],
                    'mimetype': image['mimetype'],
                }
            ],
            'provider_metadata': {},
        }

    def _round_lock_key(self) -> int:
        """Return the advisory lock key of the rounds, below the dispatch slots."""
        return -DISPATCH_MAX_TURNS - self.id

    def _request_round(self) -> tuple[dict | bool, str]:
        """Request the round and return the response, or False and the reason."""
        agent = self.agent_id or self.parent_session_id.agent_id
        session = self.with_env(self._get_completion_env())
        try:
            return {'result': session._complete(self.request_payload, agent)}, ''
        except Exception as error:
            if not isinstance(error, UserError):
                _logger.exception('AI request of session %s failed', self.id)
            self.env.cr.rollback()
            return False, short_error_reason(str(error))

    def _continue_round(self, response: dict | bool, reason: str = '') -> None:
        """Hand the response to Odoo AI, which runs the tools it calls.

        An internal user reads the reason of a failure, anyone else the
        message of Odoo AI. A session deleted meanwhile has nothing to continue.
        """
        self.env.invalidate_all()
        if not self.exists():
            return
        session = self.with_env(self._get_completion_env())
        session.env.transaction.default_env = session.env
        if response:
            session._process_completion_result(response)
        elif self.state['callback_type'] == 'channel_name':
            self.unlink()
        elif session.env.user._is_internal():
            session.sudo()._finish_exchange('failed', content=reason)
        else:
            session.sudo()._continue_agent_loop(
                {'kind': 'failure', 'code': 'request_failed'}
            )

    def _abandon_round(self, reason: str) -> None:
        """End the whole turn of a round whose result could not be handed on.

        The sessions are released first, so that no worker finds them again.
        """
        if self.state['callback_type'] == 'channel_name':
            self.unlink()
            return
        turn = self
        while parent := turn[-1:].parent_session_id:
            turn |= parent
        turn.write(
            {'loop_state': 'ready', 'resume_token': False, 'pending_tool_call': False}
        )
        commit_safe(self.env)
        turn[-1:]._continue_round(False, reason)

    def _run_round(self) -> None:
        """Request the claimed round and continue the session with its result.

        A round claimed earlier lost its worker: it fails instead of being
        requested and paid for again.
        """
        if self.muk_ai_claimed_at:
            env = self._get_completion_env()
            outcome = (
                False,
                env._('The worker of this request stopped. Please try again.'),
            )
        else:
            self.muk_ai_claimed_at = fields.Datetime.now()
            commit_safe(self.env)
            outcome = self._request_round()
        commit_safe(self.env)
        try:
            retrying(
                lambda: self._continue_round(*outcome), self.env, close_on_commit=False
            )
        except Exception as error:
            _logger.exception('AI session %s could not continue', self.id)
            self.env.cr.rollback()
            self._abandon_round(short_error_reason(str(error)))

    @api.model
    def _run_next_round(self) -> bool:
        """Run the oldest pending round no other worker holds, in a fresh cursor.

        :return: whether a round was run
        """
        with self.pool.cursor() as cr:
            sessions = api.Environment(cr, SUPERUSER_ID, {})['ai.session']
            for session in sessions.search(
                [('loop_state', '=', 'waiting_model')], order='write_date, id'
            ):
                if not try_advisory_lock(cr, session._round_lock_key()):
                    continue
                try:
                    commit_safe(session.env)
                    session.env.invalidate_all()
                    if session.exists().loop_state == 'waiting_model':
                        session._run_round()
                        cr.commit()
                        return True
                finally:
                    advisory_unlock(cr, session._round_lock_key())
        return False

    @api.model
    def _run_pending_rounds(self, stop_at: float) -> bool:
        """Run the pending rounds, and leave the rest to another worker when late.

        :param stop_at: the monotonic time after which no round starts
        :return: whether a round was run
        """
        processed = False
        while time.monotonic() < stop_at:
            if not self._run_next_round():
                return processed
            processed = True
        self.env['muk_ai.session']._wake_worker_cron()
        return processed

    # ----------------------------------------------------------
    # ORM
    # ----------------------------------------------------------

    def _save_and_submit_request(
        self,
        payload: dict,
        *,
        callback_type: str,
        request_round: int,
        request_round_limit: int,
        state: dict,
    ) -> None:
        """Save the request and hand it to a worker, not to Odoo's AI service."""
        guest = self.env.context.get('guest')
        self.write(
            {
                'loop_state': 'waiting_model',
                'request_uuid': str(uuid.uuid4()),
                'request_webhook_secret': uuid.uuid4().hex,
                'request_round': request_round,
                'request_round_limit': request_round_limit,
                'request_payload': payload,
                'request_user_id': self.env.uid,
                'request_guest_id': guest.id if guest else False,
                'request_context': self._get_request_context_snapshot(),
                'resume_token': False,
                'pending_tool_call': False,
                'muk_ai_claimed_at': False,
                'state': {**state, 'callback_type': callback_type},
            }
        )
        self._publish_response_state()
        self.env['muk_ai.session']._dispatch_odoo_ai()

    def _get_completions(
        self,
        messages: list,
        instructions: str,
        tools: list | None = None,
        **options,
    ) -> dict:
        """Answer a one-shot request of Odoo AI with the providers of MuK AI."""
        payload = {
            **options,
            'messages': messages,
            'instructions': instructions,
            'tools': tools,
        }
        return {'result': self._complete(payload)}
