from typing import Dict, List, Optional, Sequence, Tuple

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.grid_load_guard.contracts import (
    ChargeBayAccessGrant,
    ChargeBayGateDecision,
    ChargeBayRestrictionRule,
)


def crn_in_half_open(crn_at: str, crn_start: str, crn_end: str) -> bool:
    return crn_start <= crn_at < crn_end


def crn_verify_user_acl(
    charger_unit: ChargeBayCatalogItem,
    crn_grant: Optional[ChargeBayAccessGrant],
    crn_at: str,
) -> Optional[str]:
    if crn_grant is not None and crn_grant.crn_revoked:
        return "CRN_OPERATOR_SUSPENDED"
    return None


def crn_evaluate_visibility(
    charger_units: Sequence[ChargeBayCatalogItem],
    crn_rules: Sequence[ChargeBayRestrictionRule],
    crn_at: str,
    crn_grant: Optional[ChargeBayAccessGrant] = None,
) -> Tuple[List[str], List[ChargeBayGateDecision], bool, str]:
    crn_by_id: Dict[str, List[ChargeBayRestrictionRule]] = {}
    for crn_rule in crn_rules:
        crn_by_id.setdefault(crn_rule.charger_id, []).append(crn_rule)

    crn_vis: List[str] = []
    crn_blk: List[ChargeBayGateDecision] = []

    for charger_unit in sorted(charger_units, key=lambda x: x.charger_id):
        crn_irules = sorted(crn_by_id.get(charger_unit.charger_id, []), key=lambda r: (r.crn_win_start, r.crn_block_reason))
        crn_hit_reason: Optional[str] = None
        for crn_rule in crn_irules:
            if crn_rule.crn_is_blocked and crn_in_half_open(crn_at, crn_rule.crn_win_start, crn_rule.crn_win_end):
                crn_hit_reason = crn_rule.crn_block_reason
                break
        if crn_hit_reason is not None:
            crn_blk.append(ChargeBayGateDecision(charger_unit.charger_id, False, crn_hit_reason))
            continue

        if not crn_in_half_open(crn_at, charger_unit.crn_win_start, charger_unit.crn_win_end):
            crn_blk.append(ChargeBayGateDecision(charger_unit.charger_id, False, "CRN_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        crn_acl_err = crn_verify_user_acl(charger_unit, crn_grant, crn_at)
        if crn_acl_err is not None:
            crn_blk.append(ChargeBayGateDecision(charger_unit.charger_id, False, crn_acl_err))
            continue

        crn_vis.append(charger_unit.charger_id)

    if not charger_units:
        return [], crn_blk, False, "CRN_CORPUS_EMPTY"
    if not crn_vis:
        crn_top = crn_blk[0].crn_block_reason if crn_blk else "CRN_ALL_MASKED"
        return [], crn_blk, True, crn_top
    return crn_vis, crn_blk, False, ""
