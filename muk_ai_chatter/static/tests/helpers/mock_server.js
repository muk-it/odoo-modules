/** @odoo-module */

import { patch } from '@web/core/utils/patch';
import { MockServer } from '@web/../tests/helpers/mock_server';

patch(MockServer.prototype, 'muk_ai_chatter', {
    async _performRPC(route, args) {
        if (args.method === 'get_ai_sessions_summary') {
            return Object.fromEntries(
                args.args[0].map((id) => [id, { entries: [], total: 0 }]),
            );
        }
        return this._super(...arguments);
    },
});
