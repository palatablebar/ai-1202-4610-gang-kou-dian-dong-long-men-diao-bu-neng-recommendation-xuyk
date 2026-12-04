from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class ChargeBayTermRule:
    crn_rule_id: str
    crn_alias_src: str
    crn_canon_dst: str
    crn_rule_prio: int
    crn_equiv_grp: str
    crn_eff_start: str
    crn_eff_end: str

    def serialize_crn_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.crn_rule_id,
            "source_phrase": self.crn_alias_src,
            "canonical_phrase": self.crn_canon_dst,
            "priority": self.crn_rule_prio,
            "equiv_group": self.crn_equiv_grp,
            "eff_start": self.crn_eff_start,
            "eff_end": self.crn_eff_end,
        }


@dataclass(frozen=True)
class ChargeBayTokenSpan:
    crn_surface: str
    crn_normalized: str
    crn_orig_start: int
    crn_orig_end: int
    crn_rewritten: str
    crn_rule_id: str = ""

    def serialize_crn_span(self) -> Dict[str, Any]:
        return {
            "surface": self.crn_surface,
            "normalized": self.crn_normalized,
            "orig_start": self.crn_orig_start,
            "orig_end": self.crn_orig_end,
            "rewritten": self.crn_rewritten,
            "rule_id": self.crn_rule_id,
        }


@dataclass(frozen=True)
class ChargeBayOverlapWarning:
    crn_alias_src: str
    crn_first_rule: str
    crn_second_rule: str
    crn_ov_start: str
    crn_ov_end: str

    def serialize_crn_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.crn_alias_src,
            "first_rule_id": self.crn_first_rule,
            "second_rule_id": self.crn_second_rule,
            "overlap_start": self.crn_ov_start,
            "overlap_end": self.crn_ov_end,
        }


@dataclass(frozen=True)
class ChargeBayContextDirective:
    """一条历史调度指令：文本 + 可选的指令时刻（空串表示无时间戳，始终可参与消歧）。"""

    crn_text: str
    crn_at: str = ""

    def serialize_crn_directive(self) -> Dict[str, Any]:
        return {"text": self.crn_text, "at": self.crn_at}


@dataclass(frozen=True)
class ChargeBayAliasAmbiguity:
    """查询中命中、且在查询时刻仍有多种规范解释的堆场简称。"""

    crn_alias: str
    crn_matched: str
    crn_surface: str
    crn_readings: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_crn_ambiguity(self) -> Dict[str, Any]:
        return {
            "alias": self.crn_alias,
            "matched_token": self.crn_matched,
            "surface": self.crn_surface,
            "readings": list(self.crn_readings),
        }


@dataclass(frozen=True)
class ChargeBayParsedQuery:
    charger_query: str
    crn_norm_query: str
    crn_rewritten_query: str
    crn_lex_gen: int
    crn_spans: Tuple[ChargeBayTokenSpan, ...] = field(default_factory=tuple)
    crn_terms: Tuple[str, ...] = field(default_factory=tuple)
    crn_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    crn_overlaps: Tuple[ChargeBayOverlapWarning, ...] = field(default_factory=tuple)
    crn_carryover: Tuple[str, ...] = field(default_factory=tuple)
    crn_ambig: Tuple[ChargeBayAliasAmbiguity, ...] = field(default_factory=tuple)
    crn_devices: Tuple[str, ...] = field(default_factory=tuple)
    crn_ctx_trace: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_crn_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.charger_query,
            "normalized_text": self.crn_norm_query,
            "rewritten_text": self.crn_rewritten_query,
            "lexicon_generation": self.crn_lex_gen,
            "spans": [sp.serialize_crn_span() for sp in self.crn_spans],
            "expanded_terms": list(self.crn_terms),
            "equivalence_classes": {k: list(v) for k, v in self.crn_equiv_map.items()},
            "overlaps": [ow.serialize_crn_overlap() for ow in self.crn_overlaps],
            "context_carryover": list(self.crn_carryover),
            "ambiguities": [am.serialize_crn_ambiguity() for am in self.crn_ambig],
            "device_keys": list(self.crn_devices),
            "context_trace": list(self.crn_ctx_trace),
        }
