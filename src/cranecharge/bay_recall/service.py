import itertools
from typing import List, Sequence, Set, Tuple

from cranecharge.yard_query.contracts import ChargeBayAliasAmbiguity, ChargeBayParsedQuery
from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.grid_load_guard.contracts import ChargeBayVisibilitySnapshot
from cranecharge.bay_recall.contracts import ChargeBayRecallHit, ChargeBayRecallResult
from cranecharge.bay_recall.corridor_recall import crn_execute_recall

# 多解简称的解释组合数上限，超出即视为歧义不可解，直接要求补充充电条件。
_CRN_MAX_AMBIG_COMBOS = 8


class ChargeBayRecallService:
    def retrieve_crn_candidates(
        self,
        crn_parsed: ChargeBayParsedQuery,
        charger_units: Sequence[ChargeBayCatalogItem],
        crn_vis: ChargeBayVisibilitySnapshot,
        crn_tzone: str = "",
        crn_bscale: float = 1.0,
        crn_sscale: float = 1.0,
    ) -> ChargeBayRecallResult:
        crn_vset = set(crn_vis.crn_visible_ids)
        crn_vitems = [it for it in charger_units if it.charger_id in crn_vset]
        crn_ambigs = [am for am in crn_parsed.crn_ambig if len(am.crn_readings) >= 2]
        if not crn_ambigs or crn_vis.crn_all_masked or not crn_vitems:
            return crn_execute_recall(
                crn_vis_items=crn_vitems,
                crn_qterms=crn_parsed.crn_terms,
                crn_tzone=crn_tzone,
                crn_all_masked=crn_vis.crn_all_masked,
                crn_mreason=crn_vis.crn_mask_reason,
                crn_bscale=crn_bscale,
                crn_sscale=crn_sscale,
            )
        return self._crn_recall_with_disambiguation(
            crn_parsed, crn_ambigs, crn_vitems, crn_tzone, crn_bscale, crn_sscale
        )

    def _crn_recall_with_disambiguation(
        self,
        crn_parsed: ChargeBayParsedQuery,
        crn_ambigs: Sequence[ChargeBayAliasAmbiguity],
        crn_vitems: Sequence[ChargeBayCatalogItem],
        crn_tzone: str,
        crn_bscale: float,
        crn_sscale: float,
    ) -> ChargeBayRecallResult:
        """简称多解时：候选桩必须在每一种解释组合下都能召回，才允许进入回执。"""
        crn_combo_total = 1
        for crn_am in crn_ambigs:
            crn_combo_total *= len(crn_am.crn_readings)
        if crn_combo_total > _CRN_MAX_AMBIG_COMBOS:
            return ChargeBayRecallResult(
                crn_status="CRN_NEED_CHARGE_CONDITIONS",
                crn_tier_used=0,
                crn_trace=("crn:ambiguity_combo_overflow",),
                crn_hits=(),
            )

        crn_primary = crn_execute_recall(
            crn_vis_items=crn_vitems,
            crn_qterms=crn_parsed.crn_terms,
            crn_tzone=crn_tzone,
            crn_bscale=crn_bscale,
            crn_sscale=crn_sscale,
        )
        if not crn_primary.crn_hits:
            return crn_primary

        crn_drop: Set[str] = set()
        for crn_am in crn_ambigs:
            if crn_am.crn_readings:
                crn_drop.add(crn_am.crn_readings[0])
            if crn_am.crn_matched:
                crn_drop.add(crn_am.crn_matched)
        crn_base_terms = [t for t in crn_parsed.crn_terms if t not in crn_drop]

        crn_common: Set[str] = {h.charger_id for h in crn_primary.crn_hits}
        crn_trace: List[str] = list(crn_primary.crn_trace) + [
            f"crn:alias_disambiguation:{len(crn_ambigs)}"
        ]
        crn_reading_lists: List[Tuple[str, ...]] = [tuple(am.crn_readings) for am in crn_ambigs]
        for crn_combo in itertools.product(*crn_reading_lists):
            crn_variant_terms = crn_base_terms + [rd for rd in crn_combo if rd]
            crn_vres = crn_execute_recall(
                crn_vis_items=crn_vitems,
                crn_qterms=crn_variant_terms,
                crn_tzone=crn_tzone,
                crn_bscale=crn_bscale,
                crn_sscale=crn_sscale,
            )
            crn_common &= {h.charger_id for h in crn_vres.crn_hits}
            if not crn_common:
                break

        if not crn_common:
            return ChargeBayRecallResult(
                crn_status="CRN_NEED_CHARGE_CONDITIONS",
                crn_tier_used=0,
                crn_trace=tuple(crn_trace + ["crn:no_charger_usable_in_all_readings"]),
                crn_hits=(),
            )
        crn_hits: Tuple[ChargeBayRecallHit, ...] = tuple(
            h for h in crn_primary.crn_hits if h.charger_id in crn_common
        )
        return ChargeBayRecallResult(
            crn_status=crn_primary.crn_status,
            crn_tier_used=crn_primary.crn_tier_used,
            crn_trace=tuple(crn_trace + [f"crn:ambiguity_intersection:{len(crn_common)}"]),
            crn_hits=crn_hits,
        )
