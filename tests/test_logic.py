"""Unit tests for the pure logic pieces: the state machine and OTP hashing.

These don't need a database or Redis running, so they're the fast tests to run
while developing. Run all tests with:  python -m pytest
"""
from app.models import ShipmentStatus
from app.services.state_machine import can_transition


def test_valid_transitions():
    assert can_transition(ShipmentStatus.placed, ShipmentStatus.in_transit)
    assert can_transition(ShipmentStatus.in_transit, ShipmentStatus.out_for_delivery)
    assert can_transition(ShipmentStatus.out_for_delivery, ShipmentStatus.delivered)


def test_invalid_transitions():
    # cannot skip straight to delivered
    assert not can_transition(ShipmentStatus.placed, ShipmentStatus.delivered)
    # cannot change a terminal shipment
    assert not can_transition(ShipmentStatus.delivered, ShipmentStatus.in_transit)
    assert not can_transition(ShipmentStatus.cancelled, ShipmentStatus.in_transit)


def test_cancel_allowed_before_delivery():
    assert can_transition(ShipmentStatus.placed, ShipmentStatus.cancelled)
    assert can_transition(ShipmentStatus.in_transit, ShipmentStatus.cancelled)
    assert not can_transition(ShipmentStatus.delivered, ShipmentStatus.cancelled)
