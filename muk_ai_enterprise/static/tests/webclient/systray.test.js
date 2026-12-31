import { describe, expect, test } from '@odoo/hoot';
import {
    contains,
    getService,
    mountWebClient,
    patchWithCleanup,
    serverState,
} from '@web/../tests/web_test_helpers';

import { registry } from '@web/core/registry';

import { defineAIModels } from '@muk_ai/../tests/muk_ai_test_helpers';

describe.current.tags('muk_ai_enterprise');
defineAIModels();

test('the menu of MuK AI opens the chat of Odoo AI, which has no icon of its own', async () => {
    await mountWebClient();
    expect(registry.category('systray').contains('ai.systray_action')).toBe(false);
    patchWithCleanup(getService('aiChatLauncher'), {
        launchAIChat: ({ interfaceKey }) => expect.step(interfaceKey),
    });
    await contains('.mk_systray_btn').click();
    await contains('.mk_systray_odoo_ai').click();
    expect.verifySteps(['systray_ai_button']);
    expect('.mk_systray_menu').toHaveCount(0);
});

test('a user without full access gets no entry of Odoo AI', async () => {
    serverState.isRegularUser = false;
    await mountWebClient();
    await contains('.mk_systray_btn').click();
    expect('.mk_systray_menu').toHaveCount(1);
    expect('.mk_systray_odoo_ai').toHaveCount(0);
});
