==============
MuK MCP Server
==============

Implements a native MCP (Model Context Protocol) server inside Odoo,
exposing business data and operations to any MCP-compatible AI client.
The server speaks MCP Streamable HTTP at a single ``/mcp`` endpoint
using Bearer token authentication (Odoo API keys or dedicated MCP keys).

Compatible clients include Claude Desktop, Claude Code, OpenCode,
Cursor, Windsurf, Codex CLI, and any tool that supports the MCP
Streamable HTTP transport.

**Protocol revisions**

The server serves ``2026-07-28``, ``2025-11-25`` and ``2025-06-18``,
resolved per request from the ``_meta`` block, the
``MCP-Protocol-Version`` header, or the revision the session
negotiated — in that order.

``2026-07-28`` is stateless: it has no ``initialize`` handshake and no
session, identifies every request by its bearer key, replaces
capability discovery with ``server/discover``, and drops ``ping``,
``logging/setLevel`` and the ``GET /mcp`` notification stream. Requests
on that revision must carry ``protocolVersion``, ``clientInfo`` and
``clientCapabilities`` in ``_meta``.

``2025-03-26`` is no longer served. A client asking for it is answered
``2025-06-18`` rather than refused. JSON-RPC batching, removed from the
specification in ``2025-06-18``, is no longer accepted on any revision.

Installation
============

To install this module, you need to:

Download the module and add it to your Odoo addons folder. Afterward,
log on to your Odoo server and go to the Apps menu. Trigger the debug
mode and update the list by clicking on the "Update Apps List" link.
Now install the module by clicking on the install button.

Upgrade
=======

To upgrade this module, you need to:

Download the module and add it to your Odoo addons folder. Restart the
server and log on to your Odoo server. Select the Apps menu and upgrade
the module by clicking on the upgrade button.

Configuration
=============

**Creating an MCP Key**

#. Log in to Odoo and navigate to your user preferences
   (*Settings > Users > Preferences*).
#. In the **Account Security** tab, click **Add MCP Key**.
#. Enter a description (e.g. "Claude Code") and pick a **Scope**
   (*Read Only* or *Read & Write*).
#. Click **Generate Key** and copy the key immediately — it will not
   be shown again.

**Server Settings**

Navigate to *Settings > General Settings > MCP Server* to configure:

- **Session Timeout** — Hours after which inactive MCP sessions are
  cleaned up (default: 24).
- **Log Retention** — Days after which audit log entries are
  automatically deleted (default: 30).

**API Key Scopes**

Each MCP key has a scope that gates which tool categories it can
call: *Read Only* keys can call tools declared with ``category='read'``,
*Read & Write* keys can call both. Scope enforcement happens before
the tool executes; Odoo's record rules and model ACLs still apply
on top, so a key can never exceed the permissions of its owning user.

**Rate Limiting**

Each key has a configurable rate limit (requests per minute). Set to
0 for unlimited. The default is 60 requests per minute.

Client Setup
============

The MCP server endpoint is ``https://<your-odoo>/mcp``. All clients
authenticate via a Bearer token — either a dedicated MCP key (created
in user preferences) or a standard Odoo API key with ``rpc`` scope.

**Claude Code**

.. code-block:: bash

    claude mcp add odoo \
      --transport http \
      --url https://your-odoo.com/mcp \
      --header "Authorization: Bearer YOUR_MCP_KEY"

Or add it directly to your ``claude_code_config.json``:

.. code-block:: json

    {
      "mcpServers": {
        "odoo": {
          "type": "url",
          "url": "https://your-odoo.com/mcp",
          "headers": {
            "Authorization": "Bearer YOUR_MCP_KEY"
          }
        }
      }
    }

**Claude Desktop**

Add to your ``claude_desktop_config.json``:

.. code-block:: json

    {
      "mcpServers": {
        "odoo": {
          "type": "url",
          "url": "https://your-odoo.com/mcp",
          "headers": {
            "Authorization": "Bearer YOUR_MCP_KEY"
          }
        }
      }
    }

**OpenCode**

Add the server to your ``.opencode/config.json`` or
``opencode.json``:

.. code-block:: json

    {
      "mcp": {
        "odoo": {
          "type": "remote",
          "url": "https://your-odoo.com/mcp",
          "headers": {
            "Authorization": "Bearer YOUR_MCP_KEY"
          }
        }
      }
    }

**Cursor**

Add to your ``.cursor/mcp.json``:

.. code-block:: json

    {
      "mcpServers": {
        "odoo": {
          "url": "https://your-odoo.com/mcp",
          "headers": {
            "Authorization": "Bearer YOUR_MCP_KEY"
          }
        }
      }
    }

**Codex CLI**

.. code-block:: bash

    export MCP_ODOO_URL="https://your-odoo.com/mcp"
    export MCP_ODOO_KEY="YOUR_MCP_KEY"

    codex --mcp-server "odoo=$MCP_ODOO_URL" \
          --mcp-header "odoo=Authorization: Bearer $MCP_ODOO_KEY"

**cURL (testing)**

.. code-block:: bash

    curl -X POST https://your-odoo.com/mcp \
      -H "Content-Type: application/json" \
      -H "Authorization: Bearer YOUR_MCP_KEY" \
      -d '{
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {}
      }'

Playground
==========

The module ships with an in-backend **Playground** for testing tools
without hooking up an external MCP client. Open
*Settings > Technical > MCP > Playground* to access it.

The Playground:

- Lists every registered tool (Python- and database-backed) grouped
  by scope, with the same schemas the MCP ``tools/list`` method
  returns.
- Auto-renders a form for each tool's input schema so you can fill
  arguments without hand-writing JSON.
- Executes tools against the real ``/mcp`` endpoint using a
  Bearer-authenticated session — either a key you paste in
  (*Use existing*) or one generated in-place (*Generate new*).
- Displays the response, HTTP status, and round-trip time, plus a
  raw JSON-RPC view.
- Provides **Copy curl** and **Copy JSON-RPC** helpers for
  reproducing any call from the terminal or another client.

Keys entered or generated in the Playground are stored only in the
current tab's ``sessionStorage``; nothing plaintext is persisted
server-side after generation. Press ``Ctrl``+``Enter`` in the detail
pane to run the current tool.

Usage
=====

Once connected, the AI client automatically discovers all available
tools via the ``tools/list`` MCP method. The module ships with 22
built-in tools organized into two categories:

**Read Tools (14)**

- ``list_models`` — Discover available Odoo models by substring search.
- ``list_modules`` — List installed modules with versions and states.
- ``describe_model`` — Get complete field definitions for any model
  (types, labels, relations, selection values).
- ``whoami`` — Retrieve the authenticated user's name, company,
  language, timezone, and security groups.
- ``get_access_rights`` — Check the current user's CRUD permissions on a
  model and list all access control rules.
- ``search_read`` — Search records by domain and return field values with
  pagination and sorting.
- ``read_records`` — Read specific records by their database IDs.
- ``search_count`` — Count records matching a domain filter.
- ``read_group`` — Grouped aggregation (SQL GROUP BY equivalent) with
  automatic sum/count for numeric fields.
- ``get_messages`` — Retrieve chatter history, comments, and field
  tracking for a record.
- ``print_report`` — Render an ``ir.actions.report`` (PDF, text, HTML)
  for one or more records, as base64 or a one-time download link.
  Accepts the report xmlid, ``report_name``, or numeric id.
- ``export_records`` — Export records to CSV or XLSX, as base64 or a
  one-time download link. Field
  paths use ``/`` to traverse relations
  (``partner_id/name``, ``order_line/product_id/default_code``).
  Honours record rules and field access through Odoo's ``export_data``.
- ``read_resource`` — Fetch the bytes of a resource by ``odoo://`` URI
  and return them as a typed MCP content block (``text`` for textual
  mimetypes, ``image`` / ``audio`` for media, ``resource`` with a base64
  blob for everything else). Two URI shapes are supported:
  ``odoo://attachment/<id>`` for an ``ir.attachment`` row, and
  ``odoo://record/<model>/<id>/<field>`` for a Binary field on a
  record. Mimetype is auto-detected when not stored.
- ``authorize_download`` — A one-time link to fetch a file with an HTTP
  GET, so it never passes through the conversation.

.. note::

   **Binary fields are returned as URIs.** Both ``read_records`` and
   ``search_read`` substitute Binary field values with
   ``odoo://record/<model>/<id>/<field>`` references rather than
   shipping base64 inline — the LLM gets a small stable handle and
   only materializes bytes (via ``read_resource`` or the protocol-level
   ``resources/read``) when it actually needs to *see* the file.

**Write Tools (8)**

- ``create_records`` — Create new records with support for relational
  field command tuples.
- ``update_records`` — Update existing records by ID (partial writes).
  An image embedded in an HTML field is read as an
  ``odoo://record/<model>/<id>/<field>#...`` reference: keep it to keep the
  image, remove it to remove the image, embed a new one as a ``data:`` URI.
- ``delete_records`` — Permanently delete records by ID.
- ``post_message`` — Post comments or internal notes on a record's
  chatter thread and notify the contacts it mentions.
- ``schedule_activity`` — Schedule an activity on a record, by type name,
  for a user and a due date.
- ``upload_file`` — Put a file into a binary field or onto a record as an
  attachment, from an ``authorize_upload`` file, plain text or base64.
- ``authorize_upload`` — A one-time link the client sends the raw file to
  with an HTTP PUT, so the file never passes through the conversation.
- ``call_method`` — Call any public method on a model or recordset
  (private methods starting with ``_`` are blocked for safety). A read-only
  key runs the methods Odoo marks as read-only, in a transaction that cannot
  write.

Prompts
=======

Beyond tools, the server exposes MCP **prompts** — reusable, user-invoked
templates the client surfaces as slash commands (e.g.
``/mcp__odoo__summarize_record`` in Claude Code). Unlike tools, which the
model calls on its own, a prompt is chosen by the user: the client collects
its declared arguments and the server expands it into one or more chat
messages via the ``prompts/get`` method.

The module ships two examples:

- ``summarize_record`` (Python) — summarize a single record given a
  ``model`` and ``record_id``.
- ``activities_today`` (database) — list the current user's activities
  that are due today or overdue.

Any argument named ``model`` is auto-completed with matching model names
through the MCP ``completion/complete`` method.

Like tools, prompts can be authored two ways, and a database prompt
shadows a Python prompt of the same name.

**Python Prompts — From Other Addons**

Inherit ``muk_mcp.mixin`` and decorate a method with ``@mcp_prompt``. The
method returns the prompt text (a string) or a list of message dicts;
declared arguments arrive as keyword arguments.

.. code-block:: python

    from odoo import api, models

    from odoo.addons.muk_mcp.core.prompt import mcp_prompt


    class MCPMixin(models.AbstractModel):
        _inherit = 'muk_mcp.mixin'

        @api.model
        @mcp_prompt(
            name='summarize_record',
            title='Summarize a record',
            description='Summarize a single Odoo record.',
            arguments=[
                {'name': 'model', 'description': "e.g. 'sale.order'.", 'required': True},
                {'name': 'record_id', 'description': 'Record id.', 'required': True},
            ],
        )
        def _mcp_prompt_summarize_record(self, model, record_id):
            return (
                "Summarize the %s record with id %s. Call read_records, "
                "then write a short factual summary." % (model, record_id)
            )

**UI / Database Prompts**

Create prompts in the backend at *Settings > MCP > Prompts*, or ship them
as ``muk_mcp.prompt`` data records. Each prompt has a name, title,
description, an **Arguments** JSON array, and a **Body** of Python
evaluated in a sandboxed ``safe_eval`` context (same variables as UI
tools: ``env``, ``arguments``, ``json``, ``UserError``, ``logger``). Set
``result`` to the prompt text or a list of message dicts.

.. code-block:: xml

    <record id="prompt_summarize_record" model="muk_mcp.prompt">
        <field name="name">summarize_record</field>
        <field name="title">Summarize a record</field>
        <field name="description">Summarize a single Odoo record.</field>
        <field name="arguments">[
            {"name": "model", "description": "e.g. 'sale.order'.", "required": true},
            {"name": "record_id", "description": "Record id.", "required": true}
        ]</field>
        <field name="body">result = (
    "Summarize the %s record with id %s."
    % (arguments['model'], arguments['record_id'])
)
</field>
    </record>

Required arguments are validated before the body runs, so the body can
read them directly (``arguments['model']``); optional arguments use
``arguments.get('name')``.

Extending the Tool Set
======================

There are two ways to add tools. Choose based on audience:

- **Python tools** (``@mcp_tool`` decorator) — the recommended path for
  Odoo developers shipping tools inside their own addons. Code lives in
  your module, is version-controlled, testable, and runs without the
  ``safe_eval`` sandbox overhead.
- **UI tools** (database-backed) — for administrators or power users
  who want to add ad-hoc tools without deploying code.

Both coexist. If a database tool has the same name as a decorated
method tool, the database tool shadows the method tool (useful for
runtime overrides during development).

**Python Tools — From Other Addons**

Any Odoo addon can register MCP tools by inheriting ``muk_mcp.mixin``
and decorating public methods with ``@mcp_tool``. The muk_mcp scanner
walks the mixin's MRO at worker startup and exposes every decorated
method automatically — no explicit registration call needed.

Step 1 — declare the dependency in your ``__manifest__.py``:

.. code-block:: python

    {
        'name': 'My Sales Tools',
        'depends': ['muk_mcp', 'sale'],
        ...
    }

Step 2 — extend ``muk_mcp.mixin`` and decorate your methods:

.. code-block:: python

    # my_sale_mcp/models/mcp_tools.py
    from odoo import api, models

    from odoo.addons.muk_mcp.core.tool import mcp_tool


    class MCPMixin(models.AbstractModel):
        _inherit = 'muk_mcp.mixin'

        @api.model
        @mcp_tool(
            name='confirm_sale_order',
            description=(
                'Confirm a quotation by ID. Transitions the order from '
                "'draft' to 'sale' and generates the delivery."
            ),
            input_schema={
                'type': 'object',
                'properties': {
                    'id': {
                        'type': 'integer',
                        'description': 'sale.order record ID.',
                    },
                },
                'required': ['id'],
            },
            category='write',
        )
        def confirm_sale_order(self, id):
            order = self.env['sale.order'].browse(id)
            order.action_confirm()
            return {'id': order.id, 'state': order.state}

Step 3 — restart or upgrade the module. The tool appears in the next
``tools/list`` response from any MCP client.

**Decorator reference**

``@mcp_tool(name=None, description=None, input_schema=None, category='read', registry=None)``

- ``name`` — MCP tool name exposed to the AI client. Defaults to the
  Python method name. Must be unique across all installed addons.
- ``description`` — Human-readable explanation shown to the AI. When
  omitted, the first line of the method's docstring is used.
- ``input_schema`` — JSON Schema object describing the tool arguments.
  When omitted, an empty-object schema is used. Keys in
  ``properties`` become kwargs on the method call.
- ``category`` — ``'read'`` or ``'write'``. Read-scoped MCP keys can
  only call ``'read'`` tools; write-scoped keys call both. Scope is
  enforced at call time via ``MCPScopeDenied``.
- ``registry`` — Optional surface restriction. Leave ``None`` (the
  usual case) so the tool is visible to every caller. Set to
  ``'mcp'`` to restrict the tool to external MCP clients, or to a
  value added by a downstream module (``muk_ai`` adds ``'ai'`` via
  ``selection_add``) to target a specific agent. Callers pass
  ``registry=`` to ``get_tools()`` / ``get_tool_index()`` to filter.
  Comma-separated values are supported
  (``registry='mcp,cron'`` → visible on both surfaces).

**How arguments flow**

1. The MCP client sends ``tools/call`` with a JSON ``arguments`` dict.
2. ``muk_mcp.tool._call`` pops any ``context`` key, merges it into
   ``self.env.context``, then invokes the decorated method with the
   remaining keys as keyword arguments.
3. The return value is serialized via ``RecordEncoder`` (recordsets
   become ``[(id, display_name), ...]``; datetimes and bytes are
   coerced to strings).
4. Raising ``UserError`` or ``AccessError`` bubbles the message back
   to the AI client as a tool error.

**Helpers available on ``muk_mcp.mixin``**

Because your class inherits the mixin, you get this small helper for
free:

- ``self._resolve_model(name)`` — returns ``self.env[name]`` and
  raises ``UserError`` if the model does not exist.

For input normalisation, import the module-level helpers from
``odoo.addons.muk_mcp.tools.parser``:

- ``normalize_ids(ids)`` — accepts ``None``, a single int, or a list
  of ints; always returns a list.
- ``coerce_json_value(value)`` — parses JSON or Python-literal strings
  iteratively (handles double-encoded payloads from proxies); returns
  non-string input unchanged.

**Testing your tools**

Call ``muk_mcp.tool._call`` directly from a ``TransactionCase``:

.. code-block:: python

    from odoo.tests import common


    class TestMySaleTools(common.TransactionCase):

        def test_confirm_sale_order(self):
            order = self.env['sale.order'].create({...})
            text, info = self.env['muk_mcp.tool']._call(
                'confirm_sale_order', {'id': order.id}, self.env,
            )
            self.assertEqual(info['res_id'], order.id)
            self.assertEqual(order.state, 'sale')

The second return value is a ``record_info`` dict (``res_id`` /
``res_ids``) used by the audit log; ignore it if you don't need it.

**UI Tools — From the Admin Backend**

Additional tools can be created through the backend UI at
*Settings > MCP Server > Tools*. Each tool consists of:

- A name and description (exposed to the AI client).
- A JSON Schema defining the input parameters.
- Python code executed in a sandboxed ``safe_eval`` context with access
  to ``env``, ``arguments``, ``json``, ``UserError``, and ``logger``.

Tools are categorized as Read or Write and can be enabled/disabled
individually. When a UI tool shares a name with a Python tool, the UI
tool wins — useful for overriding decorator tools at runtime without
redeploying code.

**Audit Log**

Every MCP request is logged with the method, tool name, target model,
duration, and status (ok, error, denied, rate_limited). Logs are
accessible at *Settings > MCP Server > Audit Log* and are automatically
cleaned up based on the configured retention period.

**Sessions**

Sessions belong to the ``2025-06-18`` and ``2025-11-25`` revisions,
which open one through the ``initialize`` handshake; the stateless
``2026-07-28`` revision has none and identifies each request by its
bearer key alone. Each session records the revision it negotiated, so a
client that sends no ``MCP-Protocol-Version`` header is still served
under the right one.

Active sessions are visible at *Settings > MCP Server > Sessions* (in
debug mode) and can be revoked from user preferences. Sessions are
automatically cleaned up after the configured timeout.

**Allowed Origins**

Browser-originated requests are checked against an allow-list to guard
against DNS rebinding, as the Streamable HTTP transport requires. A
request without an ``Origin`` header is not browser-initiated and
passes untouched; a request whose origin is not allowed is answered
``403``.

The instance's own base URL is always allowed. Add more with the
``muk_mcp.allowed_origins`` system parameter (comma-separated), or set
``muk_mcp.allow_any_origin`` to ``True`` to disable the check entirely.

Credits
=======

Contributors
------------

* Mathias Markl <mathias.markl@mukit.at>

Author & Maintainer
-------------------

This module is maintained by the `MuK IT GmbH <https://www.mukit.at/>`_.

MuK IT is an Austrian company specialized in customizing and extending
Odoo. We develop custom solutions for your individual needs to help you
focus on your strength and expertise to grow your business.

If you want to get in touch please contact us via mail
(sale@mukit.at) or visit our website (https://mukit.at).
