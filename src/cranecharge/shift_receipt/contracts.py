from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ChargeBayEditionVector:
    crn_lex_g: int
    crn_cat_g: int
    crn_res_g: int
    crn_tel_g: int

    def serialize_crn_editions(self) -> Dict[str, int]:
        return {
            "lexicon": self.crn_lex_g,
            "catalog": self.crn_cat_g,
            "restriction": self.crn_res_g,
            "telemetry": self.crn_tel_g,
        }


@dataclass(frozen=True)
class ShiftVoucher:
    crn_receipt_id: str
    crn_issued_at: str
    crn_query_text: str
    crn_outcome_code: str
    crn_editions: ChargeBayEditionVector
    crn_edition_digest: str
    crn_item_ids: Tuple[str, ...] = field(default_factory=tuple)
    crn_feedback_cnt: int = 0
    crn_conditions: Dict[str, Any] = field(default_factory=dict)

    def serialize_crn_receipt(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.crn_receipt_id,
            "issued_at": self.crn_issued_at,
            "query_text": self.crn_query_text,
            "outcome_code": self.crn_outcome_code,
            "editions": self.crn_editions.serialize_crn_editions(),
            "edition_digest": self.crn_edition_digest,
            "item_ids": list(self.crn_item_ids),
            "feedback_count": self.crn_feedback_cnt,
            "query_conditions": dict(self.crn_conditions),
        }


@dataclass(frozen=True)
class ChargeBayReceiptCheck:
    crn_receipt_id: str
    crn_valid: bool
    crn_block_reason: str
    crn_mismatched: Tuple[str, ...] = field(default_factory=tuple)
    crn_bound_ed: Dict[str, int] = field(default_factory=dict)
    crn_live_ed: Dict[str, int] = field(default_factory=dict)
    crn_lex_revalidated: bool = False

    def serialize_crn_check(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.crn_receipt_id,
            "valid": self.crn_valid,
            "reason_code": self.crn_block_reason,
            "mismatched_slots": list(self.crn_mismatched),
            "bound_editions": dict(self.crn_bound_ed),
            "live_editions": dict(self.crn_live_ed),
            "lexicon_revalidated": self.crn_lex_revalidated,
        }
