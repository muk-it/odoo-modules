===============
MuK AI Mistral
===============

Adds **Mistral AI** as a first-class provider for ``muk_ai``. The full
Mistral catalogue ships pre-seeded with context windows and pricing, so
the only thing left to configure is your API key.

Models
======

Seeded ``muk_ai.model`` records (stable ``-latest`` aliases where Mistral
publishes one):

- ``mistral-large-4`` — Mistral Large 4 (default)
- ``mistral-5-flash`` — Mistral 5 Flash (public preview, 1M context)
- ``mistral-5-nano`` — Mistral 5 Nano (public preview, 1M context)
- ``mistral-small-latest`` — Mistral Small 4
- ``ministral-14b-latest`` — Ministral 3 14B
- ``ministral-8b-latest`` — Ministral 3 8B
- ``ministral-3b-latest`` — Ministral 3 3B
- ``zai-glm-5-4`` — Z.ai GLM 5.4 (third-party open model, 1M context, no
  built-in connectors)
- ``zai-glm-5-3`` — Z.ai GLM 5.3 (third-party open model, 1M context,
  text only, no built-in connectors)
- ``zai-glm-5-3-flash`` — Z.ai GLM 5.3 Flash (third-party open model, 1M
  context)
- ``deepseek-v4-1-flash-1017`` — DeepSeek V4.1 Flash (third-party open model,
  1M context, public preview)

Capabilities
============

The provider speaks Mistral's stateless **Conversations API**
(``POST https://api.mistral.ai/v1/conversations``) with:

- Live token and tool-call streaming
- Function / tool calling via the ``muk_mcp`` tool registry
- Image input and inline document attachments
- Structured output (JSON schema response format)
- **Web search** connector (``web_search``) with inline source citations
- **Code interpreter** connector (``code_interpreter``); code and output
  rendered as fenced blocks
- **Image generation** through the catalogued *Mistral Large 4
  Images* model: the app-side ``generate_image`` tool runs a one-shot
  conversation carrying the ``image_generation`` connector and stores
  the downloaded file, so any agent can pick Mistral as its image model

The built-in connectors are gated by the same ``supports_web_search`` /
``supports_code_interpreter`` capability flags the other muk_ai
providers expose, and can be combined with custom function tools in a
single request.

Configuration
=============

#. Install the module (depends only on ``muk_ai``).
#. Open *MuK AI → Configuration → Providers* and select **Mistral AI**.
#. Paste your Mistral API key and click **Test Connection**.
#. Pick a default model and start chatting.

Extending
=========

The provider class registers itself by mutating the shared registry at
import time::

    from odoo.addons.muk_ai.providers import REGISTRY

    from .mistral import MistralProvider

    REGISTRY[MistralProvider.name] = MistralProvider

Add further ``muk_ai.model`` records pointing at ``provider_mistral`` to
expose more models.
