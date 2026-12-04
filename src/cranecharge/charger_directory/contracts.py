from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ChargeBayCatalogItem:
    charger_id: str
    charger_title: str
    yard_block: str
    charger_code: str
    crn_tags: Tuple[str, ...]
    power_kw: float
    crn_base_score: float
    charger_exp_pos: int
    charger_is_new: bool
    crn_win_start: str
    crn_win_end: str
    crn_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_crn_item(self) -> Dict[str, Any]:
        return {
            "charger_id": self.charger_id,
            "title": self.charger_title,
            "yard_block": self.yard_block,
            "spec_code": self.charger_code,
            "tags": list(self.crn_tags),
            "power_kw": self.power_kw,
            "crn_base_score": self.crn_base_score,
            "exposure_pos": self.charger_exp_pos,
            "is_new": self.charger_is_new,
            "window_start": self.crn_win_start,
            "window_end": self.crn_win_end,
            "extra_meta": dict(self.crn_meta),
        }


@dataclass(frozen=True)
class ChargeBayRejectedRow:
    crn_row_idx: int
    crn_cand_id: str
    crn_block_reason: str
    crn_detail: str

    def serialize_crn_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.crn_row_idx,
            "candidate_id": self.crn_cand_id,
            "reason_code": self.crn_block_reason,
            "detail": self.crn_detail,
        }


@dataclass(frozen=True)
class ChargeBayStageSummary:
    crn_batch_id: str
    crn_accepted_n: int
    crn_rejected_rows: Tuple[ChargeBayRejectedRow, ...]

    def serialize_crn_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.crn_batch_id,
            "accepted_count": self.crn_accepted_n,
            "rejected": [r.serialize_crn_rejected() for r in self.crn_rejected_rows],
        }


@dataclass(frozen=True)
class ChargeBayEditionRecord:
    crn_generation: int
    crn_item_n: int
    crn_source_action: str
    crn_pub_at: str

    def serialize_crn_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.crn_generation,
            "item_count": self.crn_item_n,
            "source_action": self.crn_source_action,
            "published_at": self.crn_pub_at,
        }
