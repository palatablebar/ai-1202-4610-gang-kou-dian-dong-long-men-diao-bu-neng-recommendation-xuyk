import re
import unicodedata
from typing import Any, Dict, List, Sequence, Tuple

from cranecharge.yard_query.contracts import (
    ChargeBayContextDirective,
    ChargeBayOverlapWarning,
    ChargeBayTermRule,
    ChargeBayTokenSpan,
)

_CRN_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")

# \u6307\u4ee4\u65f6\u523b\u524d\u7f00\uff1a\u652f\u6301 "2026-12-02T09:00:00Z|\u6307\u4ee4\u6587\u672c" \u6216\u5168\u89d2\u7ad6\u7ebf\u5206\u9694\u3002
_CRN_DIRECTIVE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}T[0-9:.]+(?:Z|[+-]\d{2}:?\d{2})?)\s*[|\uff5c]\s*(.+)$",
    re.DOTALL,
)

# \u5806\u573a\u8bbe\u5907\u522b\u540d\u8868\uff08\u952e\u4e3a\u89c4\u8303\u8bbe\u5907\u952e\uff0c\u503c\u4e3a\u5f52\u4e00\u5316\u540e\u53ef\u5b50\u4e32\u5339\u914d\u7684\u8868\u9762\u522b\u540d\uff09\u3002
# \u523b\u610f\u4e0d\u6536\u5f55\u201c\u9f99\u95e8\u540a\u201d\u7b49\u6cdb\u79f0\uff0c\u907f\u514d\u628a\u4efb\u610f\u8bbe\u5907\u6307\u4ee4\u8bef\u5224\u4e3a\u540c\u8bbe\u5907\u3002
_CRN_DEVICE_ALIASES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("rtg", ("\u8f6e\u80ce\u540a", "rtg", "\u8f6e\u80ce\u5f0f\u9f99\u95e8\u540a")),
    ("rmg", ("\u8f68\u9053\u540a", "rmg", "\u8f68\u9053\u5f0f\u9f99\u95e8\u540a")),
    ("sts", ("\u5cb8\u6865", "sts", "\u6865\u540a")),
    ("reachstacker", ("\u6b63\u9762\u540a",)),
    ("stacker", ("\u5806\u9ad8\u673a",)),
)

# \u5355\u6761\u67e5\u8be2\u6700\u591a\u7ee7\u627f\u7684\u5386\u53f2\u6307\u4ee4\u6761\u6570\u3002
_CRN_MAX_CARRYOVER = 2


def crn_parse_directive(crn_raw: Any) -> ChargeBayContextDirective:
    """\u628a\u5b57\u7b26\u4e32\u6216\u5b57\u5178\u5f62\u6001\u7684\u5386\u53f2\u6307\u4ee4\u89c4\u6574\u4e3a (\u6587\u672c, \u6307\u4ee4\u65f6\u523b) \u4e8c\u5143\u7ec4\u3002"""
    if isinstance(crn_raw, dict):
        crn_txt = str(crn_raw.get("text", crn_raw.get("query", ""))).strip()
        crn_at = str(crn_raw.get("at", crn_raw.get("issued_at", ""))).strip()
        return ChargeBayContextDirective(crn_text=crn_txt, crn_at=crn_at)
    crn_line = str(crn_raw).strip()
    crn_m = _CRN_DIRECTIVE_RE.match(crn_line)
    if crn_m:
        return ChargeBayContextDirective(crn_text=crn_m.group(2).strip(), crn_at=crn_m.group(1).strip())
    return ChargeBayContextDirective(crn_text=crn_line, crn_at="")


def crn_detect_device_keys(charger_query: str) -> Tuple[str, ...]:
    """\u5728\u539f\u59cb\u67e5\u8be2\u6587\u672c\u4e0a\u8bc6\u522b\u5806\u573a\u8bbe\u5907\u952e\uff1b\u547d\u4e2d\u591a\u4e2a\u522b\u540d\u65f6\u6309\u952e\u5178\u987a\u5e8f\u53bb\u91cd\u8fd4\u56de\u3002"""
    _, crn_norm, _ = crn_project_nfkc_offsets(charger_query)
    crn_keys: List[str] = []
    for crn_key, crn_aliases in _CRN_DEVICE_ALIASES:
        if any(alias in crn_norm for alias in crn_aliases):
            crn_keys.append(crn_key)
    return tuple(crn_keys)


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


def crn_collect_ambiguous_sources(
    crn_rules: Sequence[ChargeBayTermRule],
    crn_at: str,
) -> Dict[str, Tuple[str, ...]]:
    """归集查询时刻仍生效、且映射到多个不同规范词的简称：键为归一化简称，值为按优先级排序的解释序列。"""
    crn_by_src: Dict[str, List[ChargeBayTermRule]] = {}
    for crn_rule in crn_rules:
        if crn_rule.crn_eff_start <= crn_at < crn_rule.crn_eff_end:
            _, crn_ns, _ = crn_project_nfkc_offsets(crn_rule.crn_alias_src)
            crn_key = crn_ns.strip()
            if crn_key:
                crn_by_src.setdefault(crn_key, []).append(crn_rule)
    crn_out: Dict[str, Tuple[str, ...]] = {}
    for crn_key, crn_cands in crn_by_src.items():
        crn_ranked = sorted(crn_cands, key=lambda r: (-r.crn_rule_prio, r.crn_rule_id))
        crn_readings: List[str] = []
        for crn_rule in crn_ranked:
            _, crn_cn, _ = crn_project_nfkc_offsets(crn_rule.crn_canon_dst)
            crn_reading = crn_cn.strip()
            if crn_reading and crn_reading not in crn_readings:
                crn_readings.append(crn_reading)
        if len(crn_readings) >= 2:
            crn_out[crn_key] = tuple(crn_readings)
    return crn_out


def crn_collect_context_terms(
    crn_directives: Sequence[ChargeBayContextDirective],
    crn_active_map: Dict[str, ChargeBayTermRule],
    crn_cur_terms: Sequence[str],
    crn_at: str,
    crn_cur_devices: Sequence[str],
) -> Tuple[List[str], List[str], List[str]]:
    """筛出可继承的历史指令并展开其充电条件词。

    规则：
    - 晚于查询时刻的指令一律跳过（不参与简称消歧）；
    - 当前查询与历史指令都点名设备且设备键不相交时跳过（换设备沿用旧指令会派错车）；
    - 其余指令按词典重写后把规范充电条件词并入当前查询，最多继承两条。
    """
    crn_extra: List[str] = []
    crn_used: List[str] = []
    crn_trace: List[str] = []
    crn_cur_dev_set = set(crn_cur_devices)
    for crn_dir in crn_directives:
        if len(crn_used) >= _CRN_MAX_CARRYOVER:
            break
        crn_clean = crn_dir.crn_text.strip()
        if not crn_clean:
            crn_trace.append("crn:ctx_skip_empty_directive")
            continue
        if crn_dir.crn_at and crn_dir.crn_at > crn_at:
            crn_trace.append(f"crn:ctx_skip_future_directive:{crn_dir.crn_at}")
            continue
        crn_dir_devices = set(crn_detect_device_keys(crn_clean))
        if crn_cur_dev_set and crn_dir_devices and not (crn_cur_dev_set & crn_dir_devices):
            crn_trace.append("crn:ctx_skip_device_mismatch")
            continue
        _, _, _, crn_dir_terms = crn_rewrite_with_spans(crn_clean, crn_active_map)
        for crn_tm in crn_dir_terms:
            if crn_tm and crn_tm not in crn_cur_terms and crn_tm not in crn_extra:
                crn_extra.append(crn_tm)
        crn_used.append(crn_clean)
        crn_trace.append("crn:ctx_carryover_applied")
    return crn_extra, crn_used, crn_trace

