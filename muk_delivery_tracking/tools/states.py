from __future__ import annotations

from collections.abc import Collection

TRACKING_STATES = [
    ('registered', 'Registered'),
    ('in_transit', 'In Transit'),
    ('out_for_delivery', 'Out for Delivery'),
    ('pickup', 'Ready for Pickup'),
    ('delivered', 'Delivered'),
    ('exception', 'Problem'),
    ('returned', 'Returned'),
]

FINAL_STATES = ('delivered', 'returned')

PROBLEM_STATES = ('exception', 'returned')


def summarize_states(states: Collection[str]) -> str | bool:
    """Return the state that stands for several parcels.

    A problem comes first, then the parcel that is the furthest from being
    delivered, so "delivered" means that every parcel has arrived.
    """
    progress = [state for state, _label in TRACKING_STATES]
    return next(
        (state for state in (*PROBLEM_STATES, *progress) if state in states),
        False,
    )
