import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from cranecharge.shift_receipt.contracts import ChargeBayEditionVector, ChargeBayReceiptCheck


def crn_compute_edition_digest(crn_editions: ChargeBayEditionVector, crn_iids: Sequence[str], crn_outc: str) -> str:
    crn_body = json.dumps(
        {"editions": crn_editions.serialize_crn_editions(), "items": list(crn_iids), "outcome": crn_outc, "pkg": "cranecharge"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(crn_body.encode("utf-8")).hexdigest()[:24]


def crn_build_receipt_id(crn_at: str, charger_query: str, crn_dig: str) -> str:
    crn_seed = f"{crn_at}|{charger_query}|{crn_dig}|SHF"
    return "SHF-" + hashlib.sha256(crn_seed.encode("utf-8")).hexdigest()[:12].upper()


def crn_compare_editions(
    crn_receipt_id: str,
    crn_bound: ChargeBayEditionVector,
    crn_live: ChargeBayEditionVector,
) -> ChargeBayReceiptCheck:
    crn_bm = crn_bound.serialize_crn_editions()
    crn_lm = crn_live.serialize_crn_editions()
    crn_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if crn_bm[sl] != crn_lm[sl]]
    if crn_diffs:
        return ChargeBayReceiptCheck(
            crn_receipt_id=crn_receipt_id,
            crn_valid=False,
            crn_block_reason="CRN_STALE_EDITION_MISMATCH",
            crn_mismatched=tuple(crn_diffs),
            crn_bound_ed=crn_bm,
            crn_live_ed=crn_lm,
        )
    return ChargeBayReceiptCheck(
        crn_receipt_id=crn_receipt_id,
        crn_valid=True,
        crn_block_reason="CRN_RECEIPT_VALID",
        crn_mismatched=(),
        crn_bound_ed=crn_bm,
        crn_live_ed=crn_lm,
    )


def crn_atomic_write_json(crn_dst: Path, crn_payload: Dict[str, object]) -> Path:
    crn_dst.parent.mkdir(parents=True, exist_ok=True)
    crn_tmp = crn_dst.with_suffix(crn_dst.suffix + ".tmp")
    crn_tmp.write_text(json.dumps(crn_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(crn_tmp, crn_dst)
    return crn_dst
