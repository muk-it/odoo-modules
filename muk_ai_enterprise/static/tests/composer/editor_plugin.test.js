import { expect, describe, test } from '@odoo/hoot';

import { HtmlComposerMessageField } from '@mail/views/web/fields/html_composer_message_field/html_composer_message_field';
import { MAIL_CORE_PLUGINS } from '@mail/core/common/plugin/plugin_sets';
import { defineMailModels } from '@mail/../tests/mail_test_helpers';
import {
    defineModels,
    fields,
    models,
    mountView,
    patchWithCleanup,
} from '@web/../tests/web_test_helpers';

describe.current.tags('muk_ai_enterprise');

class Composer extends models.Model {
    _name = 'muk_ai_enterprise.test_composer';
    body = fields.Html();
    composition_comment_option = fields.Char();
    _records = [{ id: 1, body: '<p>Hello</p>' }];
}

defineMailModels();
defineModels([Composer]);

test('the writing helper of MuK AI is the only one in the mail editors', async () => {
    let ids;
    patchWithCleanup(HtmlComposerMessageField.prototype, {
        getConfig() {
            const config = super.getConfig(...arguments);
            ids = config.Plugins.map((plugin) => plugin.id);
            return config;
        },
    });
    await mountView({
        type: 'form',
        resModel: 'muk_ai_enterprise.test_composer',
        resId: 1,
        arch: '<form><field name="body" widget="html_composer_message"/></form>',
    });
    for (const plugins of [ids, MAIL_CORE_PLUGINS.map((plugin) => plugin.id)]) {
        expect(plugins).toInclude('mukAiCompose');
        expect(plugins).not.toInclude('chatgpt');
    }
});
