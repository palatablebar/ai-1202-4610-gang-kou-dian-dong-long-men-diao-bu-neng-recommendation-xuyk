from typing import Sequence

from cranecharge.yard_query.contracts import ChargeBayParsedQuery
from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.grid_load_guard.contracts import ChargeBayVisibilitySnapshot
from cranecharge.bay_recall.contracts import ChargeBayRecallResult
from cranecharge.bay_recall.corridor_recall import crn_execute_recall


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
        return crn_execute_recall(
            crn_vis_items=crn_vitems,
            crn_qterms=crn_parsed.crn_terms,
            crn_tzone=crn_tzone,
            crn_all_masked=crn_vis.crn_all_masked,
            crn_mreason=crn_vis.crn_mask_reason,
            crn_bscale=crn_bscale,
            crn_sscale=crn_sscale,
        )
