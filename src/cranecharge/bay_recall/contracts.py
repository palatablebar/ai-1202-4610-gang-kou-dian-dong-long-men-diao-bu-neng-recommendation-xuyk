from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ChargeBayRecallHit:
    charger_id: str
    crn_bm25: float
    crn_sec_raw: float
    crn_rrf: float
    crn_ips: float
    crn_matched: Tuple[str, ...]
    crn_ch_note: str
    crn_tier: int = 0

    def serialize_crn_hit(self) -> Dict[str, Any]:
        return {
            "charger_id": self.charger_id,
            "bm25_raw": round(self.crn_bm25, 6),
            "secondary_raw": round(self.crn_sec_raw, 6),
            "rrf_score": round(self.crn_rrf, 6),
            "ips_weight": round(self.crn_ips, 6),
            "matched_terms": list(self.crn_matched),
            "channel_note": self.crn_ch_note,
            "relaxation_tier": self.crn_tier,
        }


@dataclass(frozen=True)
class ChargeBayRecallResult:
    crn_status: str
    crn_tier_used: int
    crn_trace: Tuple[str, ...] = field(default_factory=tuple)
    crn_hits: Tuple[ChargeBayRecallHit, ...] = field(default_factory=tuple)

    def serialize_crn_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.crn_status,
            "relaxation_tier": self.crn_tier_used,
            "relaxation_trace": list(self.crn_trace),
            "hits": [h.serialize_crn_hit() for h in self.crn_hits],
        }
