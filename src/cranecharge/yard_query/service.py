import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from cranecharge.yard_query.contracts import (
    ChargeBayAliasAmbiguity,
    ChargeBayParsedQuery,
    ChargeBayTermRule,
)
from cranecharge.yard_query.bay_terms import (
    crn_build_equivalence_classes,
    crn_collect_ambiguous_sources,
    crn_collect_context_terms,
    crn_detect_device_keys,
    crn_detect_rule_overlaps,
    crn_parse_directive,
    crn_project_nfkc_offsets,
    crn_rewrite_with_spans,
    crn_select_best_rules,
)


class ChargeBayLexiconService:
    def __init__(self, crn_conn: sqlite3.Connection) -> None:
        self._crn_conn = crn_conn

    def current_crn_lex_gen(self) -> int:
        crn_row = self._crn_conn.execute(
            "SELECT crn_generation FROM crn_edition_ledger WHERE crn_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(crn_row[0]) if crn_row else 1

    def list_crn_rules(self) -> List[ChargeBayTermRule]:
        crn_rows = self._crn_conn.execute(
            "SELECT crn_rule_id, crn_alias_src, crn_canon_dst, crn_rule_prio, crn_equiv_grp, crn_eff_start, crn_eff_end "
            "FROM crn_lexicon_rules ORDER BY crn_rule_prio DESC, crn_rule_id ASC"
        ).fetchall()
        return [
            ChargeBayTermRule(
                crn_rule_id=r[0],
                crn_alias_src=r[1],
                crn_canon_dst=r[2],
                crn_rule_prio=int(r[3]),
                crn_equiv_grp=r[4],
                crn_eff_start=r[5],
                crn_eff_end=r[6],
            )
            for r in crn_rows
        ]

    def upsert_crn_rule(self, crn_payload: Dict[str, Any], crn_at: str) -> Dict[str, Any]:
        crn_rid = str(crn_payload.get("rule_id", "")).strip()
        crn_src = str(crn_payload.get("source", crn_payload.get("source_phrase", ""))).strip()
        crn_dst = str(crn_payload.get("canonical", crn_payload.get("canonical_phrase", ""))).strip()
        if not crn_rid or not crn_src or not crn_dst:
            raise ValueError("CRN_INVALID_LEXICON_RULE")
        crn_prio = int(crn_payload.get("priority", 10))
        crn_grp = str(crn_payload.get("equiv_group", "")).strip()
        crn_es = str(crn_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        crn_ee = str(crn_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if crn_ee <= crn_es:
            raise ValueError("CRN_INVALID_EFFECTIVE_WINDOW")
        with self._crn_conn:
            self._crn_conn.execute(
                "INSERT INTO crn_lexicon_rules "
                "(crn_rule_id, crn_alias_src, crn_canon_dst, crn_rule_prio, crn_equiv_grp, crn_eff_start, crn_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(crn_rule_id) DO UPDATE SET "
                "crn_alias_src=excluded.crn_alias_src, crn_canon_dst=excluded.crn_canon_dst, "
                "crn_rule_prio=excluded.crn_rule_prio, crn_equiv_grp=excluded.crn_equiv_grp, "
                "crn_eff_start=excluded.crn_eff_start, crn_eff_end=excluded.crn_eff_end",
                (crn_rid, crn_src, crn_dst, crn_prio, crn_grp, crn_es, crn_ee),
            )
            self._crn_conn.execute(
                "UPDATE crn_edition_ledger SET crn_generation = crn_generation + 1, crn_updated_at = ? WHERE crn_domain_slot = ?",
                (crn_at, "lexicon"),
            )
        crn_gen = self.current_crn_lex_gen()
        crn_ovs = crn_detect_rule_overlaps(self.list_crn_rules())
        return {
            "rule_id": crn_rid,
            "lexicon_generation": crn_gen,
            "overlap_count": len(crn_ovs),
            "overlaps": [o.serialize_crn_overlap() for o in crn_ovs],
        }

    def parse_crn_request(
        self,
        charger_query: str,
        crn_at: str,
        crn_history: Optional[Sequence[Any]] = None,
    ) -> ChargeBayParsedQuery:
        crn_rules = self.list_crn_rules()
        crn_amap = crn_select_best_rules(crn_rules, crn_at)
        crn_ntxt, crn_rtxt, crn_sp, crn_exp = crn_rewrite_with_spans(charger_query, crn_amap)
        crn_directives = [crn_parse_directive(h) for h in (crn_history or ())]
        crn_devices = crn_detect_device_keys(charger_query)
        crn_extra, crn_used, crn_trace = crn_collect_context_terms(
            crn_directives,
            crn_amap,
            crn_exp,
            crn_at,
            crn_devices,
        )
        for crn_ct in crn_extra:
            if crn_ct not in crn_exp:
                crn_exp.append(crn_ct)
        crn_ambig = self._crn_match_ambiguities(crn_rules, crn_sp, crn_at)
        crn_eq = crn_build_equivalence_classes(crn_rules)
        crn_ovs = crn_detect_rule_overlaps(crn_rules)
        return ChargeBayParsedQuery(
            charger_query=charger_query,
            crn_norm_query=crn_ntxt,
            crn_rewritten_query=crn_rtxt,
            crn_lex_gen=self.current_crn_lex_gen(),
            crn_spans=tuple(crn_sp),
            crn_terms=tuple(crn_exp),
            crn_equiv_map=crn_eq,
            crn_overlaps=tuple(crn_ovs),
            crn_carryover=tuple(crn_used),
            crn_ambig=tuple(crn_ambig),
            crn_devices=crn_devices,
            crn_ctx_trace=tuple(crn_trace),
        )

    @staticmethod
    def _crn_match_ambiguities(
        crn_rules: List[ChargeBayTermRule],
        crn_spans: Sequence[Any],
        crn_at: str,
    ) -> List[ChargeBayAliasAmbiguity]:
        """把查询中实际命中的多解简称与其全部生效解释关联起来。"""
        crn_ambig_src = crn_collect_ambiguous_sources(crn_rules, crn_at)
        if not crn_ambig_src:
            return []
        crn_by_id = {r.crn_rule_id: r for r in crn_rules}
        crn_seen: set[str] = set()
        crn_out: List[ChargeBayAliasAmbiguity] = []
        for crn_span in crn_spans:
            if not crn_span.crn_rule_id:
                continue
            crn_rule = crn_by_id.get(crn_span.crn_rule_id)
            if crn_rule is None:
                continue
            _, crn_src_norm, _ = crn_project_nfkc_offsets(crn_rule.crn_alias_src)
            crn_key = crn_src_norm.strip()
            if crn_key and crn_key in crn_ambig_src and crn_key not in crn_seen:
                crn_seen.add(crn_key)
                crn_out.append(
                    ChargeBayAliasAmbiguity(
                        crn_alias=crn_key,
                        crn_matched=crn_span.crn_normalized,
                        crn_surface=crn_span.crn_surface,
                        crn_readings=crn_ambig_src[crn_key],
                    )
                )
        return crn_out
