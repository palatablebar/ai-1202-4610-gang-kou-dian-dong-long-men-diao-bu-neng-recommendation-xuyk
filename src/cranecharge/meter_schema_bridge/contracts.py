from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass(frozen=True)
class ChargeBayTelemetryPoint:
    charger_id: str
    crn_obs_val: float
    crn_obs_unit: str
    crn_schema_ver: str
    crn_sampled_at: str
    crn_arrived_at: str
    crn_exp_arm: str = ""
    crn_arm_impr: int = 0
    crn_arm_fail: int = 0

    def serialize_crn_point(self) -> Dict[str, Any]:
        return {
            "charger_id": self.charger_id,
            "raw_value": self.crn_obs_val,
            "unit": self.crn_obs_unit,
            "schema_ver": self.crn_schema_ver,
            "sampled_at": self.crn_sampled_at,
            "ingested_at": self.crn_arrived_at,
            "arm": self.crn_exp_arm,
            "exposures": self.crn_arm_impr,
            "failures": self.crn_arm_fail,
        }


@dataclass(frozen=True)
class ChargeBayResolvedSignal:
    charger_id: str
    crn_canon_val: float
    crn_obs_unit: str
    crn_zscore: float
    crn_src_kind: str
    crn_schema_ver: str
    crn_fb_reason: str = ""
    crn_decay: float = 1.0

    def serialize_crn_signal(self) -> Dict[str, Any]:
        return {
            "charger_id": self.charger_id,
            "canonical_value": round(self.crn_canon_val, 6),
            "unit": self.crn_obs_unit,
            "z_score": round(self.crn_zscore, 6),
            "source_kind": self.crn_src_kind,
            "schema_ver": self.crn_schema_ver,
            "fallback_reason": self.crn_fb_reason,
            "decay_factor": round(self.crn_decay, 6),
        }


@dataclass(frozen=True)
class ChargeBayGuardrailSummary:
    crn_ctrl_n: int = 0
    crn_trt_n: int = 0
    crn_trt_fail: int = 0
    crn_chi2: float = 0.0
    crn_fail_rate: float = 0.0
    crn_breached: bool = False
    crn_breach_msg: str = ""

    def serialize_crn_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.crn_ctrl_n,
            "treatment_exposures": self.crn_trt_n,
            "treatment_failures": self.crn_trt_fail,
            "srm_chi2": round(self.crn_chi2, 6),
            "failure_rate": round(self.crn_fail_rate, 6),
            "breached": self.crn_breached,
            "breach_reason": self.crn_breach_msg,
        }


@dataclass(frozen=True)
class ChargeBaySignalBundle:
    crn_tel_gen: int
    crn_active_schema: str
    crn_signals: Dict[str, ChargeBayResolvedSignal] = field(default_factory=dict)
    crn_guardrail: ChargeBayGuardrailSummary = field(default_factory=ChargeBayGuardrailSummary)

    def serialize_crn_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.crn_tel_gen,
            "active_schema": self.crn_active_schema,
            "signals": {k: v.serialize_crn_signal() for k, v in sorted(self.crn_signals.items())},
            "guardrail": self.crn_guardrail.serialize_crn_guardrail(),
        }
