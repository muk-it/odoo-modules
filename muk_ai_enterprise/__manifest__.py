{
    'name': 'MuK AI Enterprise',
    'summary': 'Run the AI of Odoo Enterprise on your own models, with MuK AI in front',
    'description': """
        Runs the AI features of Odoo Enterprise on the providers of MuK AI
        Assistant: AI fields, AI server actions, agents and their tools, the
        writing helpers, web search and image generation use your models, your
        keys and your regions instead of Odoo's AI service and its credits.
        The spend is booked and limited with the budgets of MuK AI, and MuK AI
        becomes the assistant of the systray, the command palette and the
        email composer.
    """,
    'version': '20.0.2.0.0',
    'category': 'Productivity',
    'license': 'LGPL-3',
    'author': 'MuK IT',
    'website': 'http://www.mukit.at',
    'live_test_url': 'https://youtu.be/9gj5_5A4WyA',
    'contributors': [
        'Mathias Markl <mathias.markl@mukit.at>',
    ],
    'depends': [
        'ai',
        'muk_ai_chatter',
    ],
    'data': [
        'views/mail_compose_message.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'muk_ai_enterprise/static/src/**/*',
        ],
        'web.assets_unit_tests': [
            'muk_ai_enterprise/static/tests/**/*',
        ],
    },
    'images': [
        'static/description/banner.png',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
