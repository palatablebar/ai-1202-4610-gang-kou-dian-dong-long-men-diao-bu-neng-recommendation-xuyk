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
        }
