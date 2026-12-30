"""Validated per-request actions and numeric reference thresholds."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from app.registry import ACTIONS, REGISTRY, EntityRegistry


PROFILES = Path(__file__).resolve().parents[1] / "config" / "policies.json"


@dataclass(frozen=True, slots=True)
class PrivacyPolicy:
    min_reference: int = 80
    min_lead: int = 35
    actions: Mapping[str, str] = field(default_factory=dict)
    registry: EntityRegistry = field(default_factory=lambda: REGISTRY, repr=False)

    def __post_init__(self) -> None:
        for value in (self.min_reference, self.min_lead):
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError("Policy thresholds must be integers from 0 to 100.")
        if not isinstance(self.actions, Mapping):
            raise ValueError("Policy actions must be a label-to-action mapping.")
        for label, action in self.actions.items():
            if label not in self.registry or action not in ACTIONS:
                raise ValueError(f"Unknown entity or invalid action for {label}.")
            spec = self.registry[label]
            if not spec.configurable and action != spec.default_action:
                raise ValueError(f"Cannot override mandatory action for {label}.")
        object.__setattr__(self, "actions", MappingProxyType(dict(self.actions)))

    def action_for(self, label: str) -> str:
        if label not in self.registry:
            raise ValueError(f"Unsupported entity type {label}.")
        return self.actions.get(label, self.registry[label].default_action)

    @property
    def masks(self) -> dict[str, str]:
        return {k: s.mask for k, s in self.registry.items() if self.action_for(k) == "REDACT"}

    @classmethod
    def from_profile(cls, name: str, *, path: Path = PROFILES) -> "PrivacyPolicy":
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
            raise ValueError("Use a lowercase policy profile name.")
        profiles = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(profiles, dict) or name not in profiles:
            raise ValueError(f"Unknown policy profile {name}.")
        config = profiles[name]
        if not isinstance(config, dict) or config.keys() - {"min_reference", "min_lead", "actions"}:
            raise ValueError(f"Invalid policy profile {name}.")
        return cls(**config)


DEFAULT_POLICY = PrivacyPolicy()
