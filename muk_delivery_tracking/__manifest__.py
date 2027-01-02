{
    'name': 'MuK Delivery Tracking',
    'summary': 'Follow the status of your shipments in Odoo',
    'description': """
        This module asks the carrier for the status of every shipped parcel and
        shows it with its history on the delivery order, on the sales order and
        in the customer portal. A problem creates an activity for the person in
        charge, and the customer can be informed with an email for every status.
    """,
    'version': '17.0.1.0.0',
    'category': 'Inventory/Delivery',
    'license': 'LGPL-3',
    'author': 'MuK IT',
    'website': 'http://www.mukit.at',
    'live_test_url': 'https://youtu.be/FmFqCWZ6DFY',
    'contributors': [
        'Mathias Markl <mathias.markl@mukit.at>',
    ],
    'depends': [
        'stock_delivery',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/security.xml',
        'data/ir_cron.xml',
        'data/mail_template.xml',
        'templates/portal.xml',
        'views/delivery_carrier.xml',
        'views/sale_order.xml',
        'views/stock_picking.xml',
    ],
    'images': [
        'static/description/banner.png',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
