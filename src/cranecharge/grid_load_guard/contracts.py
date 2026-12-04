from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ChargeBayRestrictionRule:
    charger_id: str
    crn_block_reason: str
    crn_win_start: str
    crn_win_end: str
    crn_is_blocked: bool

    def serialize_crn_restriction(self) -> Dict[str, Any]:
        return {
            "charger_id": self.charger_id,
            "reason_code": self.crn_block_reason,
            "win_start": self.crn_win_start,
            "win_end": self.crn_win_end,
            "suspended": self.crn_is_blocked,
        }


@dataclass(frozen=True)
class ChargeBayAccessGrant:
    crn_user_id: str
    crn_tenant: str
    crn_role: str
    crn_win_start: str
    crn_win_end: str
    crn_revoked: bool

    def serialize_crn_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.crn_user_id,
            "tenant": self.crn_tenant,
            "role": self.crn_role,
            "win_start": self.crn_win_start,
            "win_end": self.crn_win_end,
            "revoked": self.crn_revoked,
        }


@dataclass(frozen=True)
class ChargeBayGateDecision:
    charger_id: str
    crn_allowed: bool
    crn_block_reason: str

    def serialize_crn_decision(self) -> Dict[str, Any]:
        return {
            "charger_id": self.charger_id,
            "allowed": self.crn_allowed,
            "reason_code": self.crn_block_reason,
        }


@dataclass(frozen=True)
class ChargeBayVisibilitySnapshot:
    crn_rest_gen: int
    crn_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    crn_blocked: Tuple[ChargeBayGateDecision, ...] = field(default_factory=tuple)
    crn_all_masked: bool = False
    crn_mask_reason: str = ""

    def serialize_crn_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.crn_rest_gen,
            "visible_ids": list(self.crn_visible_ids),
            "blocked": [b.serialize_crn_decision() for b in self.crn_blocked],
            "all_masked": self.crn_all_masked,
            "mask_reason": self.crn_mask_reason,
        }
