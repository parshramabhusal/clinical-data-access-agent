"""Evaluate access requests against the PBAC policy file.

A request is permitted only if a rule matches the requester's role, the stated purpose
and the dataset's level, and every requested column falls in a class the rule allows.
Columns in a rule's review classes turn the decision into needs_review (a human decides).
Anything else is denied. The default is always deny.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

DEFAULT_POLICY = Path(__file__).resolve().parents[1] / "config" / "policies.yaml"


@dataclass
class AccessRequest:
    role: str
    purpose: str
    dataset: str
    columns: list[str]


@dataclass
class Decision:
    effect: str                     # permit | needs_review | deny
    rule_id: str | None
    allowed_columns: list[str] = field(default_factory=list)
    review_columns: list[str] = field(default_factory=list)
    denied_columns: list[str] = field(default_factory=list)
    obligations: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class PolicyEngine:
    def __init__(self, path: str | Path = DEFAULT_POLICY):
        self.policy = yaml.safe_load(Path(path).read_text())
        self.version = str(self.policy["version"])

    def column_class(self, column: str) -> str:
        return self.policy["columns"].get(column, "direct_identifier")

    def dataset_level(self, dataset: str) -> str | None:
        ds = self.policy["datasets"].get(dataset)
        return ds["level"] if ds else None

    def evaluate(self, req: AccessRequest) -> Decision:
        level = self.dataset_level(req.dataset)
        if level is None:
            return Decision("deny", None, reasons=[f"Unknown dataset '{req.dataset}'."])
        if not req.columns:
            return Decision("deny", None, reasons=["No columns requested."])

        for rule in self.policy["rules"]:
            if req.role not in rule.get("roles", []):
                continue
            if "purposes" in rule and req.purpose not in rule["purposes"]:
                continue
            if level not in rule.get("levels", []):
                continue
            if rule["effect"] == "deny":
                return Decision("deny", rule["id"], denied_columns=list(req.columns),
                                reasons=[f"Rule '{rule['id']}': role '{req.role}' may not access {level} data."])
            allowed, review, denied = [], [], []
            for col in req.columns:
                cls = self.column_class(col)
                if cls in rule.get("allow_classes", []):
                    allowed.append(col)
                elif cls in rule.get("review_classes", []):
                    review.append(col)
                else:
                    denied.append(col)
            reasons = [f"Matched rule '{rule['id']}' (role={req.role}, purpose={req.purpose}, level={level})."]
            if denied:
                reasons.append(f"Columns not allowed for this role and purpose: {', '.join(denied)}.")
                return Decision("deny", rule["id"], allowed, review, denied, rule.get("obligations", []), reasons)
            if review:
                reasons.append(f"Columns need human review before release: {', '.join(review)}.")
                return Decision("needs_review", rule["id"], allowed, review, [], rule.get("obligations", []), reasons)
            return Decision("permit", rule["id"], allowed, [], [], rule.get("obligations", []), reasons)

        return Decision("deny", None, denied_columns=list(req.columns),
                        reasons=[f"No rule permits role '{req.role}' with purpose '{req.purpose}' on {level} data (default deny)."])
