"""The shipment status state machine.

A shipment can only move along allowed transitions. This stops a partner from,
say, jumping a shipment straight from placed to delivered, or changing anything
after it is already delivered or cancelled.
"""
from app.models import ShipmentStatus

ALLOWED: dict[ShipmentStatus, set[ShipmentStatus]] = {
    ShipmentStatus.placed: {ShipmentStatus.in_transit, ShipmentStatus.cancelled},
    ShipmentStatus.in_transit: {ShipmentStatus.out_for_delivery, ShipmentStatus.cancelled},
    ShipmentStatus.out_for_delivery: {ShipmentStatus.delivered, ShipmentStatus.cancelled},
    ShipmentStatus.delivered: set(),     # terminal
    ShipmentStatus.cancelled: set(),     # terminal
}


def can_transition(current: ShipmentStatus, new: ShipmentStatus) -> bool:
    return new in ALLOWED.get(current, set())
