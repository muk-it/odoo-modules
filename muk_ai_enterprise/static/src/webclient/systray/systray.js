import { registry } from '@web/core/registry';
import { user } from '@web/core/user';

import SystrayAction from '@ai/web/systray_action';

import { MukAISystray } from '@muk_ai/webclient/systray/systray';

registry.category('systray').remove('ai.systray_action');

/** The systray button of Odoo AI as an entry of the MuK AI menu. */
export class OdooAIEntry extends SystrayAction {
    static template = 'muk_ai_enterprise.OdooAIEntry';
    user = user;
}

MukAISystray.components = { ...MukAISystray.components, OdooAIEntry };
