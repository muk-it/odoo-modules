=================
MuK AI Enterprise
=================

Runs the AI features of Odoo Enterprise on the providers of MuK AI Assistant:
AI fields, AI server actions, agents and their tools, the writing helpers, web
search and image generation use your models, your keys and your regions
instead of Odoo's AI service and its credits. The spend is booked and limited
with the budgets of MuK AI, and MuK AI becomes the assistant of the systray,
the command palette and the email composer.

Installation
============

To install this module, you need to:

Download the module and add it to your Odoo addons folder. Afterward, log on to
your Odoo server and go to the Apps menu. Trigger the debug mode and update the
list by clicking on the "Update Apps List" link. Now install the module by
clicking on the install button.

Upgrade
=======

To upgrade this module, you need to:

Download the module and add it to your Odoo addons folder. Restart the server
and log on to your Odoo server. Select the Apps menu and upgrade the module by
clicking on the upgrade button.

Configuration
=============

Open MuK AI > Configuration > Providers and give a provider an API key, a
default chat model and a default image model. Odoo AI uses the default chat
model of the default provider. The agents of Odoo AI run on the MuK AI session
workers, so the server needs its cron workers running.

Usage
=====

Use the AI features of Odoo as before. A web search needs a provider with a
search of its own, such as OpenAI, Anthropic or Google. A request a provider
refuses shows the reason to internal users. The spend is listed under MuK AI >
Reports > Usage with the purpose Odoo AI and counts against the monthly budgets.
The cost Odoo shows itself, in the Usage tab of an agent, stays at zero.

The systray, the command palette and the email composer offer MuK AI. Odoo AI
at the bottom of the MuK AI menu opens the chat of Odoo AI for the view on
screen.

Embeddings, which Odoo makes of the sources of an agent and of Helpdesk tickets,
use your models with MuK AI Knowledge Enterprise, and the transcription of calls
and voice notes with MuK AI Voice Enterprise. Without them, and for reading web
pages, Odoo's service is used.

Credits
=======

Contributors
------------

* Mathias Markl <mathias.markl@mukit.at>

Author & Maintainer
-------------------

This module is maintained by the `MuK IT GmbH <https://www.mukit.at/>`_.

MuK IT is an Austrian company specialized in customizing and extending Odoo.
We develop custom solutions for your individual needs to help you focus on
your strength and expertise to grow your business.

If you want to get in touch please contact us via mail
(sale@mukit.at) or visit our website (https://mukit.at).
