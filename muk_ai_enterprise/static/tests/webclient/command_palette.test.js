import { animationFrame, describe, expect, press, test } from '@odoo/hoot';
import { runAllTimers } from '@odoo/hoot-mock';
import {
    contains,
    getService,
    mountWebClient,
    onRpc,
    patchWithCleanup,
} from '@web/../tests/web_test_helpers';

import { AIChatPlugin } from '@muk_ai/core/chat_plugin/chat_plugin';
import { defineAIModels } from '@muk_ai/../tests/muk_ai_test_helpers';

describe.current.tags('muk_ai_enterprise');
defineAIModels();

async function search(text) {
    await press(['control', 'k']);
    await animationFrame();
    await contains('.o_command_palette_search input').edit(text, { confirm: false });
    await runAllTimers();
    await animationFrame();
}

test.tags('desktop');
test('a search without a match, and the menu search, ask MuK AI what was typed', async () => {
    onRpc('muk_ai.session', 'start', ({ args: [, text] }) => {
        expect.step(text);
    });
    await mountWebClient();
    patchWithCleanup(getService('aiChatLauncher'), {
        launchAIChat: () => expect.step('Odoo AI'),
    });
    for (const text of ['zzz who owes us money', '/zzz open quotations']) {
        await search(text);
        expect('.o_command img[src^="/ai/"]').toHaveCount(0);
        await contains('.o_command:contains(Ask AI)').click();
        await animationFrame();
        await animationFrame();
    }
    expect.verifySteps(['zzz who owes us money', 'zzz open quotations']);
    expect(getService(AIChatPlugin).windows).toHaveLength(2);
});
