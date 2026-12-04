from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.meter_schema_bridge.contracts import (
    ChargeBayGuardrailSummary,
    ChargeBayResolvedSignal,
    ChargeBayTelemetryPoint,
)

_CRN_PRI_UNIT = "kW"
_CRN_ALT_UNIT = "kWh_15m"
_CRN_ALT_SCALE = Decimal("4.0000000000")


def crn_convert_to_canonical_unit(crn_val: float, crn_unit: str) -> Tuple[float, str]:
    crn_cu = crn_unit.strip()
    crn_dv = Decimal(str(crn_val))
    if crn_cu == _CRN_PRI_UNIT:
        crn_q = crn_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(crn_q), _CRN_PRI_UNIT
    if crn_cu == _CRN_ALT_UNIT:
        crn_c = (crn_dv * _CRN_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(crn_c), _CRN_PRI_UNIT
    raise ValueError(f"CRN_UNSUPPORTED_UNIT: {crn_cu}")


def crn_welford_standardize(crn_vals: Dict[str, float], crn_eps: float = 1e-9) -> Dict[str, float]:
    if not crn_vals:
        return {}
    crn_keys = sorted(crn_vals)
    crn_n = 0
    crn_mu = 0.0
    crn_m2 = 0.0
    for crn_k in crn_keys:
        crn_x = float(crn_vals[crn_k])
        crn_n += 1
        crn_d1 = crn_x - crn_mu
        crn_mu += crn_d1 / crn_n
        crn_d2 = crn_x - crn_mu
        crn_m2 += crn_d1 * crn_d2
    crn_var = max(0.0, crn_m2 / crn_n)
    crn_den = math.sqrt(crn_var + crn_eps)
    return {crn_k: (float(crn_vals[crn_k]) - crn_mu) / crn_den for crn_k in crn_keys}


def crn_time_decay(crn_samp_iso: str, crn_at: str, crn_hl_h: float = 24.0) -> float:
    crn_t0 = datetime.fromisoformat(crn_samp_iso.replace("Z", "+00:00"))
    crn_t1 = datetime.fromisoformat(crn_at.replace("Z", "+00:00"))
    crn_age = max(0.0, (crn_t1 - crn_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * crn_age / max(1.0, crn_hl_h))


def crn_compute_srm_guardrail(
    crn_readings: Sequence[ChargeBayTelemetryPoint],
    crn_at: str,
) -> ChargeBayGuardrailSummary:
    _ = (crn_readings, crn_at)
    return ChargeBayGuardrailSummary()


def crn_resolve_point_in_time_signals(
    charger_units: Sequence[ChargeBayCatalogItem],
    crn_readings: Sequence[ChargeBayTelemetryPoint],
    crn_at: str,
) -> Dict[str, ChargeBayResolvedSignal]:
    crn_latest: Dict[str, ChargeBayTelemetryPoint] = {}
    crn_late = set()
    for crn_obs in crn_readings:
        if crn_obs.crn_sampled_at <= crn_at and crn_obs.crn_arrived_at <= crn_at:
            crn_prev = crn_latest.get(crn_obs.charger_id)
            if crn_prev is None or (crn_obs.crn_sampled_at, crn_obs.crn_arrived_at) >= (crn_prev.crn_sampled_at, crn_prev.crn_arrived_at):
                crn_latest[crn_obs.charger_id] = crn_obs
        else:
            crn_late.add(crn_obs.charger_id)

    crn_nums: Dict[str, float] = {}
    crn_st: Dict[str, Tuple[str, str, str, float]] = {}
    for charger_unit in sorted(charger_units, key=lambda x: x.charger_id):
        crn_obs = crn_latest.get(charger_unit.charger_id)
        if crn_obs is not None:
            try:
                crn_cv, _ = crn_convert_to_canonical_unit(crn_obs.crn_obs_val, crn_obs.crn_obs_unit)
                crn_dc = crn_time_decay(crn_obs.crn_sampled_at, crn_at)
                crn_nums[charger_unit.charger_id] = crn_cv
                crn_st[charger_unit.charger_id] = ("telemetry_live", crn_obs.crn_schema_ver, "", crn_dc)
                continue
            except ValueError:
                pass
        crn_fbr = "CRN_TELEMETRY_LATE_FALLBACK" if charger_unit.charger_id in crn_late else "CRN_CATALOG_NOMINAL_FALLBACK"
        crn_nums[charger_unit.charger_id] = float(charger_unit.power_kw)
        crn_st[charger_unit.charger_id] = ("catalog_fallback", "nominal", crn_fbr, 1.0)

    crn_zmap = crn_welford_standardize(crn_nums)
    crn_res: Dict[str, ChargeBayResolvedSignal] = {}
    for crn_iid in sorted(crn_nums):
        crn_sk, crn_sv, crn_fb, crn_dc = crn_st[crn_iid]
        crn_res[crn_iid] = ChargeBayResolvedSignal(
            charger_id=crn_iid,
            crn_canon_val=crn_nums[crn_iid],
            crn_obs_unit=_CRN_PRI_UNIT,
            crn_zscore=crn_zmap.get(crn_iid, 0.0),
            crn_src_kind=crn_sk,
            crn_schema_ver=crn_sv,
            crn_fb_reason=crn_fb,
            crn_decay=crn_dc,
        )
    return crn_res
