# MuK AI Cloudflare

Adds **Cloudflare Workers AI** as a provider for `muk_ai`, optionally routed
through a named Cloudflare AI Gateway so usage is tracked under it. All you
need is your Cloudflare account id and an API token: the endpoint and the model
catalogue are derived from them. It also adds Cloudflare's **Web Search API**
as a web search backend.

Depends only on `muk_ai` — the Cloudflare translator is self-contained.

## Installation

To install this module, you need to:

Download the module and add it to your Odoo addons folder. Afterward,
log on to your Odoo server and go to the Apps menu. Trigger the debug
mode and update the list by clicking on the "Update Apps List" link.
Now install the module by clicking on the install button.

## Upgrade

To upgrade this module, you need to:

Download the module and add it to your Odoo addons folder. Restart the
server and log on to your Odoo server. Select the Apps menu and
upgrade the module by clicking on the upgrade button.

## Why a separate provider

Cloudflare Workers AI advertises "OpenAI compatibility", but that only covers
the older **Chat Completions** API (`/v1/chat/completions`). The OpenAI
provider of `muk_ai` targets OpenAI's newer **Responses** API
(`/v1/responses`), which Cloudflare does not implement, so subclassing it fails
as soon as a real conversation starts (a model listing still works). This
module implements Chat Completions directly, the same "not the Responses API"
translation the Anthropic provider already does for another vendor.

## What ships

A new Selection value — **Cloudflare Workers AI** — on _MuK AI → Configuration
→ Providers_:

- An **Account ID** field instead of a URL. The endpoint
  `https://api.cloudflare.com/client/v4/accounts/<id>/ai/v1` is built from it,
  so there is no URL to type.
- An **API Token** field in place of the generic API key, sent as
  `Authorization: Bearer <token>`.
- A **Gateway ID** field. If set, it is sent as the `cf-aig-gateway-id` header,
  which routes inference requests through that
  [AI Gateway](https://developers.cloudflare.com/ai-gateway/usage/providers/workersai/)
  for usage tracking. The URL does not change.
- A **Fetch Models** button next to _Test Connection_. It creates or updates a
  `muk_ai.model` record for each chat or image model of the account;
  everything else (embeddings, speech, translation, guardrails) is skipped,
  since `muk_ai` only catalogues chat and image models. Running it again
  updates the existing records.
  - If a Gateway ID is set and that gateway has a
    [spend-limit rule](https://developers.cloudflare.com/ai-gateway/features/spend-limits/)
    restricting Workers AI to specific models, only those are fetched, which
    is what the gateway will serve.
  - Otherwise every model of the account's public catalogue is fetched.

Live token streaming and function/tool calling against the `muk_mcp` registry
work as with the other providers.

## Web search through Cloudflare

Cloudflare's [Web Search API](https://developers.cloudflare.com/web-search/)
(open beta) is offered as three **Web Search Backends** in the MuK AI settings,
one per search provider Cloudflare runs it on: _Cloudflare Web Search
(Ceramic)_, _(Exa)_ and _(Linkup)_. An agent whose **Web Search** is
_Automatic_ or _Search Backend_ then searches through it on every provider,
this one included. Each search is billed to the account's AI Gateway credits at
the search provider's list price and shows in the gateway's logs.

- **Web Search API Key**: a Cloudflare API token with _Account → Workers AI →
  Read_ and _Account → AI Gateway → Read_.
- **Web Search URL**: the Cloudflare account id, optionally followed by
  `/<gateway id>`. Without a gateway id, searches go through the account's
  `default` gateway. Anything else is refused, and the request only ever goes
  to `api.cloudflare.com`.

The API filters neither by site nor by date: a site goes into the query as
`site:`, and a freshness window is left out.

## Models from other vendors

The chat endpoint also serves other vendors' models (Anthropic, OpenAI, Google
and others), billed to AI Gateway credits through
[Unified Billing](https://developers.cloudflare.com/ai-gateway/features/unified-billing/),
under ids such as `anthropic/claude-sonnet-4.5` or `openai/gpt-5-mini`.
**Fetch Models** lists only the Workers AI catalogue, so add such a model by
hand under the provider, with its id as the model name and its pricing.
Cloudflare does not document tool calling for those models on this endpoint:
start a chat with the model and have it read a record before you give it to an
agent that depends on tools.

## Pricing

Cloudflare's model search API does not return pricing. Every fetched model
comes in with its input and output rate at 0 and a note on the record saying
so. Review and correct the pricing
([Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/))
before relying on the per-session cost tracking of `muk_ai`.

## Configuration

Open _MuK AI → Configuration → Providers_, create a provider and select
**Cloudflare Workers AI**:

1. Enter your **Account ID** (Cloudflare dashboard, Account Home, right-hand
   sidebar).
2. Enter an **API Token** with Workers AI permissions.
3. Optionally enter a **Gateway ID** (Account Home → AI Gateway) to track usage
   under that gateway. Leave it empty to call Workers AI directly.
4. Click **Test Connection**, then **Fetch Models**, and fill in the pricing of
   the models you use.

## Credits

### Authors

- Avunu LLC

### Contributors

- Tim Lattin
- Kevin Shenk

### Maintainer

This module is maintained by [MuK IT GmbH](https://www.mukit.at).
