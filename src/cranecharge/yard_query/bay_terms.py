import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from cranecharge.yard_query.contracts import (
    ChargeBayOverlapWarning,
    ChargeBayTermRule,
    ChargeBayTokenSpan,
)

_CRN_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def crn_project_nfkc_offsets(charger_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    crn_spans: List[Tuple[int, int]] = []
    crn_chars: List[str] = []
    crn_pos = 0
    crn_len = len(charger_query)
    while crn_pos < crn_len:
        crn_end = crn_pos + 1
        while crn_end < crn_len and unicodedata.combining(charger_query[crn_end]):
            crn_end += 1
        crn_cluster = charger_query[crn_pos:crn_end]
        crn_nfkc = unicodedata.normalize("NFKC", crn_cluster)
        crn_bare = "".join(ch for ch in crn_nfkc if not unicodedata.combining(ch))
        crn_low = crn_bare.lower()
        for crn_ch in crn_low:
            crn_chars.append(crn_ch)
            crn_spans.append((crn_pos, crn_end))
        crn_pos = crn_end
    return crn_spans, "".join(crn_chars), crn_chars


def crn_detect_rule_overlaps(crn_rules: Sequence[ChargeBayTermRule]) -> List[ChargeBayOverlapWarning]:
    crn_grouped: Dict[str, List[ChargeBayTermRule]] = {}
    for crn_rule in crn_rules:
        _, crn_k, _ = crn_project_nfkc_offsets(crn_rule.crn_alias_src)
        crn_grouped.setdefault(crn_k.strip(), []).append(crn_rule)
    crn_warns: List[ChargeBayOverlapWarning] = []
    for crn_src in sorted(crn_grouped):
        crn_ord = sorted(crn_grouped[crn_src], key=lambda r: (r.crn_eff_start, r.crn_eff_end, r.crn_rule_id))
        for crn_i in range(len(crn_ord)):
            crn_l = crn_ord[crn_i]
            for crn_j in range(crn_i + 1, len(crn_ord)):
                crn_r = crn_ord[crn_j]
                if crn_r.crn_eff_start < crn_l.crn_eff_end and crn_l.crn_eff_start < crn_r.crn_eff_end:
                    if crn_l.crn_canon_dst != crn_r.crn_canon_dst:
                        crn_warns.append(
                            ChargeBayOverlapWarning(
                                crn_alias_src=crn_src,
                                crn_first_rule=crn_l.crn_rule_id,
                                crn_second_rule=crn_r.crn_rule_id,
                                crn_ov_start=max(crn_l.crn_eff_start, crn_r.crn_eff_start),
                                crn_ov_end=min(crn_l.crn_eff_end, crn_r.crn_eff_end),
                            )
                        )
    return crn_warns


def crn_build_equivalence_classes(crn_rules: Sequence[ChargeBayTermRule]) -> Dict[str, Tuple[str, ...]]:
    crn_parent: Dict[str, str] = {}

    def crn_find(crn_node: str) -> str:
        while crn_parent[crn_node] != crn_node:
            crn_parent[crn_node] = crn_parent[crn_parent[crn_node]]
            crn_node = crn_parent[crn_node]
        return crn_node

    def crn_unite(crn_a: str, crn_b: str) -> None:
        crn_parent.setdefault(crn_a, crn_a)
        crn_parent.setdefault(crn_b, crn_b)
        crn_ra, crn_rb = crn_find(crn_a), crn_find(crn_b)
        if crn_ra != crn_rb:
            if crn_ra < crn_rb:
                crn_parent[crn_rb] = crn_ra
            else:
                crn_parent[crn_ra] = crn_rb

    for crn_rule in sorted(crn_rules, key=lambda r: r.crn_rule_id):
        _, crn_sn, _ = crn_project_nfkc_offsets(crn_rule.crn_alias_src)
        _, crn_cn, _ = crn_project_nfkc_offsets(crn_rule.crn_canon_dst)
        crn_sc, crn_cc = crn_sn.strip(), crn_cn.strip()
        if crn_sc and crn_cc:
            crn_unite(crn_sc, crn_cc)
            if crn_rule.crn_equiv_grp:
                crn_unite(crn_rule.crn_equiv_grp.lower(), crn_cc)

    crn_buckets: Dict[str, List[str]] = {}
    for crn_node in sorted(crn_parent):
        crn_buckets.setdefault(crn_find(crn_node), []).append(crn_node)
    crn_classes: Dict[str, Tuple[str, ...]] = {}
    for crn_members in crn_buckets.values():
        crn_sorted_m = tuple(sorted(set(crn_members)))
        crn_classes[crn_sorted_m[0]] = crn_sorted_m
    return crn_classes


def crn_select_best_rules(crn_rules: Sequence[ChargeBayTermRule], crn_at: str) -> Dict[str, ChargeBayTermRule]:
    crn_active: Dict[str, List[ChargeBayTermRule]] = {}
    for crn_rule in crn_rules:
        if crn_rule.crn_eff_start <= crn_at < crn_rule.crn_eff_end:
            _, crn_ns, _ = crn_project_nfkc_offsets(crn_rule.crn_alias_src)
            crn_key = crn_ns.strip()
            if crn_key:
                crn_active.setdefault(crn_key, []).append(crn_rule)
    crn_chosen: Dict[str, ChargeBayTermRule] = {}
    for crn_key, crn_cands in crn_active.items():
        crn_ranked = sorted(crn_cands, key=lambda r: (-r.crn_rule_prio, r.crn_rule_id))
        crn_chosen[crn_key] = crn_ranked[0]
    return crn_chosen


def crn_rewrite_with_spans(
    charger_query: str,
    crn_active_map: Dict[str, ChargeBayTermRule],
) -> Tuple[str, str, List[ChargeBayTokenSpan], List[str]]:
    crn_cspans, crn_norm_txt, _ = crn_project_nfkc_offsets(charger_query)
    crn_tok_spans: List[ChargeBayTokenSpan] = []
    crn_parts: List[str] = []
    crn_exp: List[str] = []
    crn_seen = set()

    for crn_m in _CRN_TOKEN_RE.finditer(crn_norm_txt):
        crn_ns, crn_ne = crn_m.start(), crn_m.end()
        if crn_ns >= len(crn_cspans) or crn_ne - 1 >= len(crn_cspans):
            continue
        crn_os = crn_cspans[crn_ns][0]
        crn_oe = crn_cspans[crn_ne - 1][1]
        crn_surf = charger_query[crn_os:crn_oe]
        crn_tn = crn_m.group(0)
        crn_hit_rule = crn_active_map.get(crn_tn)
        if crn_hit_rule is None:
            for crn_sk in sorted(crn_active_map, key=lambda k: (-len(k), k)):
                if crn_sk in crn_tn:
                    crn_hit_rule = crn_active_map[crn_sk]
                    break
        if crn_hit_rule is not None:
            _, crn_cn, _ = crn_project_nfkc_offsets(crn_hit_rule.crn_canon_dst)
            crn_rw = crn_cn.strip()
            crn_rid = crn_hit_rule.crn_rule_id
        else:
            crn_rw = crn_tn
            crn_rid = ""
        crn_tok_spans.append(
            ChargeBayTokenSpan(
                crn_surface=crn_surf,
                crn_normalized=crn_tn,
                crn_orig_start=crn_os,
                crn_orig_end=crn_oe,
                crn_rewritten=crn_rw,
                crn_rule_id=crn_rid,
            )
        )
        crn_parts.append(crn_rw)
        for crn_w in crn_rw.split():
            if crn_w and crn_w not in crn_seen:
                crn_seen.add(crn_w)
                crn_exp.append(crn_w)
        if crn_tn and crn_tn not in crn_seen:
            crn_seen.add(crn_tn)
            crn_exp.append(crn_tn)

    return crn_norm_txt, " ".join(crn_parts), crn_tok_spans, crn_exp


def crn_merge_dialog_context(crn_cur_terms: List[str], crn_history: List[str]) -> Tuple[str, ...]:
    crn_extra: List[str] = []
    for crn_hint in crn_history[:2]:
        crn_clean = crn_hint.strip()
        if crn_clean and crn_clean not in crn_cur_terms:
            crn_extra.append(crn_clean)
    return tuple(crn_extra)

