=====================
MuK Delivery Tracking
=====================

This module asks the carrier for the status of every shipped parcel and shows it
with its history on the delivery order, on the sales order and in the customer
portal. A problem creates an activity for the person in charge, and the customer
can be informed with an email for every status.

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

The module needs a delivery method whose provider reports a status, such as MuK
Delivery GLS, DPD, DHL Paket or Post AT. Status Updates is on by default and can be
turned off on the delivery method.

The Customer Emails page of the delivery method holds an email template for each
status: In Transit, Out for Delivery, Ready for Pickup, Delivered, Problem and
Returned. A status without a template sends no email, which is the default. The
module brings a template for every status. They can be edited or replaced by any
other template for transfers.

An email is sent once when the shipment changes to the status. A status that is
over before the carrier is asked again is skipped, and a shipment with several
parcels sends one email for its summarized status. Registered has no email: use
the Email Confirmation in the Inventory settings of Odoo for that.

The scheduled action "MuK Delivery Tracking: Update Shipment Status" runs every
three hours.

Usage
=====

A delivery order with a tracking number shows the Shipment Status and, on the
Shipment Tracking page, the history of its parcels. The status is updated until
every parcel is delivered or returned, for at most 30 days after shipping. Update
asks the carrier right away. The transfers can be filtered and grouped by the
status.

With several parcels, a problem is shown first, otherwise the status of the
parcel that is the furthest from being delivered.

Development
===========

A provider supports status updates by implementing one method on
``delivery.carrier``. It returns the history of a parcel, the oldest event first,
and needs no dependency on this module:

.. code-block:: python

    def _<delivery_type>_get_tracking_events(self, tracking_number):
        return [
            {
                'state': 'in_transit',
                'date': datetime(2026, 12, 31, 9, 30),
                'code': 'HUB',
                'description': 'The parcel was handed over to the carrier.',
                'location': 'Vienna',
            },
        ]

The states are ``registered``, ``in_transit``, ``out_for_delivery``, ``pickup``,
``delivered``, ``exception`` and ``returned``. The date is naive and in UTC. Only
the state is required.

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
