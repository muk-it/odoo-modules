import { usePlugin } from '@odoo/owl';

import { CommandPalette } from '@web/core/commands/command_palette';
import { _t } from '@web/core/l10n/translation';
import { registry } from '@web/core/registry';
import { patch } from '@web/core/utils/patch';

import '@ai/core/web/command_palette';

import { AIChatPlugin } from '@muk_ai/core/chat_plugin/chat_plugin';

/**
 * Start a MuK AI chat in a window and send it what was typed.
 * @param {object} chat the chat plugin
 * @param {string} [text] the first message
 * @returns {Promise<void>}
 */
async function askMukAI(chat, text) {
    const id = await chat.createSession();
    chat.openWindow(id);
    if (text?.trim()) {
        const session = chat.acquire(id);
        await session.ready;
        session.state.input = text.trim();
        await session.send();
        chat.release(id);
    }
}

registry.category('command_provider').add(
    'ask_ai',
    {
        namespace: '/',
        provide({ searchValue }) {
            const chat = usePlugin(AIChatPlugin);
            return [
                {
                    action: () => askMukAI(chat, searchValue),
                    category: 'app',
                    name: _t('Ask AI'),
                },
            ];
        },
    },
    { force: true },
);

patch(CommandPalette.prototype, {
    setup() {
        super.setup();
        const chat = usePlugin(AIChatPlugin);
        this.aiChatLauncher = {
            launchAIChat: ({ userMessage }) => askMukAI(chat, userMessage),
        };
    },
});
