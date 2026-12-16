{
    'name': 'MuK AI Cloudflare',
    'summary': 'Cloudflare Workers AI provider and Web Search backend for the '
    'MuK AI Assistant',
    'description': """
        Adds Cloudflare Workers AI as a provider for muk_ai, optionally
        routed through a named Cloudflare AI Gateway for usage tracking.
        Only the account id and an API token are needed: the endpoint and
        the model catalogue are derived from them. Also adds Cloudflare's
        Web Search API as a web search backend.
    """,
    'version': '18.0.1.0.0',
    'category': 'Productivity',
    'license': 'LGPL-3',
    'author': 'Avunu LLC',
    'website': 'https://avu.nu',
    'contributors': [
        'Tim Lattin',
        'Kevin Shenk',
    ],
    'depends': [
        'muk_ai',
    ],
    'data': [
        'views/provider_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
