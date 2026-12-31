# MuK AI Enterprise

[![Odoo 20.0](https://img.shields.io/badge/Odoo-20.0-714B67?style=flat-square)](https://apps.odoo.com/apps/modules/muk_ai_enterprise)
![Enterprise](https://img.shields.io/badge/EE-%E2%9C%93-33627E?style=flat-square)
![Odoo.sh](https://img.shields.io/badge/Odoo.sh-%E2%9C%93-1C3A4C?style=flat-square)
![On-Premise](https://img.shields.io/badge/On--Premise-%E2%9C%93-33627E?style=flat-square)
[![License LGPL v3](https://img.shields.io/badge/License-LGPL_v3-blue?style=flat-square)](LICENSE)
[![YouTube demo](https://img.shields.io/badge/YouTube-demo-FF0000?style=flat-square&logo=youtube&logoColor=white)](https://youtu.be/9gj5_5A4WyA)
[![Website mukit.at](https://img.shields.io/badge/Website-mukit.at-243742?style=flat-square)](https://www.mukit.at)

**Run the AI of Odoo Enterprise on your own models.** AI fields, server
actions, agents, web search and image generation use the provider, the key and
the region you set up in MuK AI, instead of Odoo's AI service and its credits.
Install it, and they do.

![A chat with an agent of Odoo AI, answered by the provider of MuK AI](static/description/screenshot_agent.png)

## Features

- **AI fields and server actions**: they run on your default chat model, with
  their prompts and rules as they are.
- **Agents, skills and tools**: Odoo's agents keep their skills, tools and
  confirmations; only the model changes.
- **Web search and images**: searches use the provider's own search and link
  their sources, images its default image model.
- **One budget**: the spend is listed as _Odoo AI_ in the usage of MuK AI and
  stops at its monthly budgets.
- **One assistant**: MuK AI takes the place of Odoo AI in the systray, the
  command palette and the email composer; _Odoo AI_ in its menu still opens
  Odoo's chat.
- **An error stays an error**: a request your provider refuses is never passed
  on to Odoo's service.

![The usage of MuK AI with the spend of Odoo AI](static/description/screenshot_usage.png)

## Getting started

1. Install **MuK AI Enterprise** next to MuK AI and the AI app of Odoo
   Enterprise.
2. Under **MuK AI > Configuration > Providers**, give a provider an API key, a
   default chat model and a default image model.
3. Use Odoo's AI as before, and follow the spend under
   **MuK AI > Reports > Usage**.

There is nothing else to set. Embeddings, which Odoo makes of the sources of an
agent and of Helpdesk tickets, use your models with **MuK AI Knowledge
Enterprise**, and the transcription of voice and calls with **MuK AI Voice
Enterprise**. Without them, and for reading web pages, Odoo's service is used.

## Support

Issues and merge requests are welcome. Maintained by
[MuK IT GmbH](https://www.mukit.at), Vienna. Contact: sale@mukit.at
