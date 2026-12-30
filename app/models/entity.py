"""Identifier spans shared by the V1 detectors."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Entity:
    """A label and a zero-based, end-exclusive span in the original message."""

    type: str
    start: int
    end: int
