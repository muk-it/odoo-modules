import { MAIL_CORE_PLUGINS } from '@mail/core/common/plugin/plugin_sets';
import { HtmlComposerMessageField } from '@mail/views/web/fields/html_composer_message_field/html_composer_message_field';

import { patch } from '@web/core/utils/patch';

import { ChatGPTPlugin } from '@ai/editor/plugins/chatgpt_plugin';

MAIL_CORE_PLUGINS.splice(MAIL_CORE_PLUGINS.indexOf(ChatGPTPlugin), 1);

patch(HtmlComposerMessageField.prototype, {
    getConfig() {
        const config = super.getConfig(...arguments);
        config.Plugins = config.Plugins.filter((plugin) => plugin !== ChatGPTPlugin);
        return config;
    },
});
