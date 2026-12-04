import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.bay_recall.contracts import ChargeBayRecallHit
from cranecharge.meter_schema_bridge.contracts import ChargeBayResolvedSignal
from cranecharge.charge_ranker.contracts import ChargeBayRankedEntry


def crn_stable_softmax(crn_logits: Sequence[float], crn_temp: float = 1.0) -> List[float]:
    if not crn_logits:
        return []
    crn_t = max(1e-6, float(crn_temp))
    crn_sc = [float(x) / crn_t for x in crn_logits]
    crn_pk = max(crn_sc)
    crn_ex = [math.exp(x - crn_pk) for x in crn_sc]
    crn_dn = sum(crn_ex)
    if crn_dn <= 0.0:
        return [1.0 / len(crn_logits) for _ in crn_logits]
    return [v / crn_dn for v in crn_ex]


def crn_select_entries(
    crn_hits: Sequence[ChargeBayRecallHit],
    crn_imap: Dict[str, ChargeBayCatalogItem],
    crn_smap: Dict[str, ChargeBayResolvedSignal],
    crn_limit: int,
) -> List[ChargeBayRankedEntry]:
    crn_sc: List[Tuple[float, ChargeBayCatalogItem, ChargeBayRecallHit, ChargeBayResolvedSignal]] = []
    for crn_hit in crn_hits:
        charger_unit = crn_imap[crn_hit.charger_id]
        crn_sig = crn_smap[crn_hit.charger_id]
        crn_tp = crn_hit.crn_tier * 0.25
        crn_val = (crn_hit.crn_rrf * 32.0) + (charger_unit.crn_base_score * 1.2) + max(-0.4, min(0.4, crn_sig.crn_zscore * 0.15)) - crn_tp
        crn_sc.append((crn_val, charger_unit, crn_hit, crn_sig))
    crn_sc.sort(key=lambda r: (-r[0], r[1].charger_id))
    crn_prs = crn_stable_softmax([r[0] for r in crn_sc], crn_temp=1.0)
    crn_res: List[ChargeBayRankedEntry] = []
    for crn_idx, (crn_val, charger_unit, crn_hit, crn_sig) in enumerate(crn_sc[:crn_limit]):
        crn_rsn = "CRN_RELAXED_RANKED" if crn_hit.crn_tier > 0 else "CRN_DIRECT_RANKED"
        crn_res.append(
            ChargeBayRankedEntry(
                charger_id=charger_unit.charger_id,
                charger_title=charger_unit.charger_title,
                yard_block=charger_unit.yard_block,
                crn_score=crn_val,
                crn_prob=crn_prs[crn_idx],
                crn_sig_val=crn_sig.crn_canon_val,
                crn_sig_src=crn_sig.crn_src_kind,
                crn_fb_reason=crn_sig.crn_fb_reason,
                crn_dec_reason=crn_rsn,
            )
        )
    return crn_res

