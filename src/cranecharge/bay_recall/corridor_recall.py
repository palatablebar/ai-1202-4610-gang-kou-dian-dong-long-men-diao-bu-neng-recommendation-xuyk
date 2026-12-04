import math
import re
from typing import Dict, List, Sequence, Tuple

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.bay_recall.contracts import ChargeBayRecallHit, ChargeBayRecallResult

_CRN_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def crn_doc_tokens(charger_unit: ChargeBayCatalogItem) -> List[str]:
    crn_pass = str(charger_unit.crn_meta.get("passage", ""))
    crn_comb = f"{charger_unit.charger_title} {charger_unit.charger_code} {' '.join(charger_unit.crn_tags)} {crn_pass}".lower()
    crn_base = _CRN_DOC_TOK_RE.findall(crn_comb)
    crn_pcs = list(crn_base)
    for crn_tk in crn_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in crn_tk) and len(crn_tk) >= 2:
            for crn_bi in range(len(crn_tk) - 1):
                crn_pcs.append(crn_tk[crn_bi:crn_bi + 2])
    return crn_pcs


def crn_query_subterms(crn_terms: Sequence[str]) -> List[str]:
    crn_out: List[str] = []
    crn_seen = set()
    for crn_tm in crn_terms:
        crn_cl = crn_tm.lower().strip()
        if crn_cl and crn_cl not in crn_seen:
            crn_seen.add(crn_cl)
            crn_out.append(crn_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in crn_cl) and len(crn_cl) >= 2:
            for crn_bi in range(len(crn_cl) - 1):
                crn_bg = crn_cl[crn_bi:crn_bi + 2]
                if crn_bg not in crn_seen:
                    crn_seen.add(crn_bg)
                    crn_out.append(crn_bg)
    return crn_out


def crn_bm25_scores(
    charger_units: Sequence[ChargeBayCatalogItem],
    crn_qterms: Sequence[str],
    crn_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    crn_ndocs = len(charger_units)
    if crn_ndocs == 0:
        return {}, {}
    crn_exp_q = crn_query_subterms(crn_qterms)
    crn_tok_map = {it.charger_id: crn_doc_tokens(it) for it in charger_units}
    crn_avg = sum(len(t) for t in crn_tok_map.values()) / float(crn_ndocs)
    if crn_avg <= 0.0:
        return {}, {}
    crn_df: Dict[str, int] = {}
    for crn_tlist in crn_tok_map.values():
        for crn_ut in set(crn_tlist):
            crn_df[crn_ut] = crn_df.get(crn_ut, 0) + 1

    crn_scores: Dict[str, float] = {}
    crn_m_map: Dict[str, Tuple[str, ...]] = {}
    for charger_unit in charger_units:
        crn_dtoks = crn_tok_map[charger_unit.charger_id]
        crn_dlen = len(crn_dtoks)
        crn_tf: Dict[str, int] = {}
        for crn_t in crn_dtoks:
            crn_tf[crn_t] = crn_tf.get(crn_t, 0) + 1
        crn_tot = 0.0
        crn_matched: List[str] = []
        crn_blob = f"{charger_unit.charger_title} {charger_unit.charger_code} {' '.join(charger_unit.crn_tags)} {charger_unit.crn_meta.get('passage', '')}".lower()
        for crn_qt in crn_exp_q:
            crn_fr = crn_tf.get(crn_qt, 0)
            if crn_fr == 0 and crn_qt in crn_blob:
                crn_fr = 1
            if crn_fr > 0:
                crn_matched.append(crn_qt)
                crn_dfv = crn_df.get(crn_qt, 1)
                crn_idf = math.log(1.0 + (crn_ndocs - crn_dfv + 0.5) / (crn_dfv + 0.5))
                crn_den = crn_fr + 1.5 * (0.25 + 0.75 * (crn_dlen / crn_avg))
                crn_tot += crn_idf * (crn_fr * 2.5) / crn_den
        if crn_tot > 0.0:
            crn_scores[charger_unit.charger_id] = crn_tot * crn_bscale
            crn_m_map[charger_unit.charger_id] = tuple(sorted(set(crn_matched)))
    return crn_scores, crn_m_map


def crn_secondary_channel_score(
    charger_unit: ChargeBayCatalogItem,
    crn_qterms: Sequence[str],
    crn_tzone: str,
    crn_sscale: float = 1.0,
) -> Tuple[float, str]:
    crn_cl = charger_unit.charger_code.lower()
    crn_tt = " ".join(charger_unit.crn_tags).lower()
    crn_ph = 0.50 if any(t and (t in crn_cl or crn_cl.startswith(t)) for t in crn_qterms) else 0.0
    crn_th = sum(1 for t in crn_qterms if t and t in crn_tt)
    crn_co = crn_th / float(max(1, len(crn_qterms)))
    crn_zb = 0.35 if (crn_tzone and charger_unit.yard_block == crn_tzone) else 0.0
    return (crn_ph + 0.5 * crn_co + crn_zb) * crn_sscale, "crn_feature_bridge_channel"


def crn_ips_weight(crn_exp_pos: int) -> float:
    crn_p = max(1, int(crn_exp_pos))
    crn_prop = 1.0 / math.log2(crn_p + 1.0)
    return min(2.0, 1.0 / crn_prop)


def _crn_dual_pass(
    crn_vis_items: Sequence[ChargeBayCatalogItem],
    crn_qterms: Sequence[str],
    crn_tzone: str,
    crn_bscale: float,
    crn_sscale: float,
    crn_tier: int,
) -> List[ChargeBayRecallHit]:
    crn_pool = [it for it in crn_vis_items if not crn_tzone or it.yard_block == crn_tzone]
    if not crn_pool:
        return []
    crn_bmap, crn_mmap = crn_bm25_scores(crn_pool, crn_qterms, crn_bscale=crn_bscale)
    if not crn_bmap:
        return []
    crn_smap: Dict[str, float] = {}
    crn_nmap: Dict[str, str] = {}
    for charger_unit in crn_pool:
        if charger_unit.charger_id in crn_bmap:
            crn_sv, crn_nt = crn_secondary_channel_score(charger_unit, crn_qterms, crn_tzone, crn_sscale=crn_sscale)
            crn_smap[charger_unit.charger_id] = crn_sv
            crn_nmap[charger_unit.charger_id] = crn_nt

    crn_bord = sorted(crn_bmap, key=lambda iid: (-crn_bmap[iid], iid))
    crn_sord = sorted(crn_smap, key=lambda iid: (-crn_smap[iid], iid))
    crn_brk = {iid: idx + 1 for idx, iid in enumerate(crn_bord)}
    crn_srk = {iid: idx + 1 for idx, iid in enumerate(crn_sord)}
    crn_imap = {it.charger_id: it for it in crn_pool}

    crn_out: List[ChargeBayRecallHit] = []
    for crn_iid in crn_bord:
        crn_ra = crn_brk[crn_iid]
        crn_rb = crn_srk.get(crn_iid, len(crn_sord) + 1)
        crn_rrf = (1.0 / (60.0 + crn_ra)) + (1.0 / (60.0 + crn_rb))
        crn_iw = crn_ips_weight(crn_imap[crn_iid].charger_exp_pos)
        crn_out.append(
            ChargeBayRecallHit(
                charger_id=crn_iid,
                crn_bm25=crn_bmap[crn_iid],
                crn_sec_raw=crn_smap.get(crn_iid, 0.0),
                crn_rrf=crn_rrf * (0.85 + 0.15 * crn_iw),
                crn_ips=crn_iw,
                crn_matched=crn_mmap.get(crn_iid, ()),
                crn_ch_note=crn_nmap.get(crn_iid, "crn_rrf"),
                crn_tier=crn_tier,
            )
        )
    crn_out.sort(key=lambda h: (-h.crn_rrf, h.charger_id))
    return crn_out


def crn_execute_recall(
    crn_vis_items: Sequence[ChargeBayCatalogItem],
    crn_qterms: Sequence[str],
    crn_tzone: str = "",
    crn_all_masked: bool = False,
    crn_mreason: str = "",
    crn_bscale: float = 1.0,
    crn_sscale: float = 1.0,
) -> ChargeBayRecallResult:
    if crn_all_masked:
        return ChargeBayRecallResult(
            crn_status=crn_mreason or "CRN_ALL_MASKED",
            crn_tier_used=0,
            crn_trace=("crn:all_candidates_masked",),
            crn_hits=(),
        )
    if not crn_vis_items:
        return ChargeBayRecallResult(
            crn_status="CRN_CORPUS_EMPTY",
            crn_tier_used=0,
            crn_trace=("crn:visible_corpus_empty",),
            crn_hits=(),
        )
    crn_trc: List[str] = ["crn:tier0_strict_visible_recall"]
    crn_rhits = _crn_dual_pass(crn_vis_items, crn_qterms, crn_tzone, crn_bscale, crn_sscale, crn_tier=0)

    if not crn_rhits and crn_tzone:
        crn_rhits = _crn_dual_pass(crn_vis_items, crn_qterms, "", crn_bscale, crn_sscale, crn_tier=0)

    if not crn_rhits:
        crn_trc.append("crn:zero_relevant_hits")
        return ChargeBayRecallResult(
            crn_status="CRN_ZERO_RELEVANT_HITS",
            crn_tier_used=0,
            crn_trace=tuple(crn_trc),
            crn_hits=(),
        )
    crn_tu = crn_rhits[0].crn_tier
    crn_code = "CRN_RELAXED_OK" if crn_tu > 0 else "CRN_OK"
    return ChargeBayRecallResult(
        crn_status=crn_code,
        crn_tier_used=crn_tu,
        crn_trace=tuple(crn_trc),
        crn_hits=tuple(crn_rhits),
    )
