"""Temperature scaling and 2-threshold hysteresis policy engine."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from childsafe_api.domain.models import ActionType, DomainType, LabelName

_LABELS: tuple[str, ...] = (
    LabelName.VIOLENCE.value,
    LabelName.DISTURBING.value,
    LabelName.NSFW.value,
)
_LOGIT_CLAMP = 60.0
_HYSTERESIS_REQUIRED_HITS = 2


def _sigmoid(value: float) -> float:
    clamped = max(-_LOGIT_CLAMP, min(_LOGIT_CLAMP, value))
    if clamped >= 0.0:
        exp_neg = math.exp(-clamped)
        return 1.0 / (1.0 + exp_neg)
    exp_pos = math.exp(clamped)
    return exp_pos / (1.0 + exp_pos)


@dataclass(frozen=True)
class CalibrationConfig:
    """Per-label temperature scaling and global/domain thresholds from calibration.json."""

    temperature: dict[str, float]
    tau: dict[str, float]
    tau_med: dict[str, float]
    tau_high: dict[str, float]
    tau_by_domain: dict[str, dict[str, float]] = field(default_factory=dict)
    tau_med_by_domain: dict[str, dict[str, float]] = field(default_factory=dict)
    tau_high_by_domain: dict[str, dict[str, float]] = field(default_factory=dict)
    domain_calibration: bool = True

    @classmethod
    def from_json_file(cls, path: Path) -> CalibrationConfig:
        """Load CalibrationConfig strictly from a UTF-8 JSON file."""
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            temperature={k: float(v) for k, v in raw["temperature"].items()},
            tau={k: float(v) for k, v in raw["tau"].items()},
            tau_med={k: float(v) for k, v in raw["tau_med"].items()},
            tau_high={k: float(v) for k, v in raw["tau_high"].items()},
            tau_by_domain={
                label: {dom: float(val) for dom, val in dom_map.items()}
                for label, dom_map in raw.get("tau_by_domain", {}).items()
            },
            tau_med_by_domain={
                label: {dom: float(val) for dom, val in dom_map.items()}
                for label, dom_map in raw.get("tau_med_by_domain", {}).items()
            },
            tau_high_by_domain={
                label: {dom: float(val) for dom, val in dom_map.items()}
                for label, dom_map in raw.get("tau_high_by_domain", {}).items()
            },
            domain_calibration=bool(raw.get("domain_calibration", True)),
        )

    def get_thresholds(self, label: str, domain: DomainType) -> tuple[float, float]:
        """Return (tau_med, tau_high) for label, preferring domain-calibrated values."""
        dom_key = domain.value
        if self.domain_calibration:
            med_val = self.tau_med_by_domain.get(label, {}).get(dom_key)
            high_val = self.tau_high_by_domain.get(label, {}).get(dom_key)
            if med_val is not None and high_val is not None:
                return med_val, high_val
        return self.tau_med[label], self.tau_high[label]


def apply_temperature_scaling(
    logits: dict[str, float],
    calib: CalibrationConfig,
) -> dict[str, float]:
    """Convert raw logits to calibrated probabilities via sigmoid(z / T)."""
    probs: dict[str, float] = {}
    for label, z in logits.items():
        temp = calib.temperature.get(label, 1.0)
        if temp <= 0.0:
            raise ValueError(f"Temperature for label '{label}' must be positive, got {temp}")
        probs[label] = round(_sigmoid(float(z) / temp), 6)
    return probs


def evaluate_tiered_policy(
    probs: dict[str, float],
    domain: DomainType,
    calib: CalibrationConfig,
    hyst_hits: dict[str, int],
    *,
    is_safe_start: bool = False,
) -> tuple[ActionType, str | None, dict[str, int]]:
    """Evaluate 2-threshold hysteresis policy.

    Rules:
    - prob >= tau_high -> immediate HARD_BLOCK
    - prob >= tau_med  -> increment hit counter; trigger HARD_BLOCK at 2 consecutive hits
    - prob < tau_med   -> reset hit counter to 0

    During safe_start, the same strict immediate/consecutive decision applies to protect frame 0.
    """
    _ = is_safe_start  # Reserved for caller telemetry / future soft-start tuning
    new_hits: dict[str, int] = dict(hyst_hits)
    triggered_label: str | None = None
    best_prob = -1.0

    for label in _LABELS:
        if label not in probs:
            continue
        prob = float(probs[label])
        tau_med, tau_high = calib.get_thresholds(label, domain)

        if prob >= tau_high:
            new_hits[label] = max(new_hits.get(label, 0) + 1, _HYSTERESIS_REQUIRED_HITS)
            if prob > best_prob:
                best_prob = prob
                triggered_label = label
        elif prob >= tau_med:
            count = new_hits.get(label, 0) + 1
            new_hits[label] = count
            if count >= _HYSTERESIS_REQUIRED_HITS and prob > best_prob:
                best_prob = prob
                triggered_label = label
        else:
            new_hits[label] = 0

    if triggered_label is not None:
        return ActionType.HARD_BLOCK, triggered_label, new_hits
    return ActionType.ALLOW, None, new_hits
