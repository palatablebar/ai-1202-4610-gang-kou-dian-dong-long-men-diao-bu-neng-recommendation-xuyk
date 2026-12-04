import json
from typing import Any, Dict, List, Sequence, Tuple

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem, ChargeBayRejectedRow

_CRN_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def crn_validate_stage_rows(
    crn_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[ChargeBayCatalogItem], List[ChargeBayRejectedRow]]:
    crn_ok: List[ChargeBayCatalogItem] = []
    crn_bad: List[ChargeBayRejectedRow] = []
    crn_seen_keys = set()

    for crn_idx, crn_rec in enumerate(crn_raw_batch):
        if not isinstance(crn_rec, dict):
            crn_bad.append(ChargeBayRejectedRow(crn_idx, "", "CRN_MALFORMED_ROW", "charger row must be dict"))
            continue
        crn_iid = str(crn_rec.get("charger_id", crn_rec.get("item_id", ""))).strip()
        crn_ttl = str(crn_rec.get("title", crn_rec.get("charger_title", ""))).strip()
        crn_zn = str(crn_rec.get("yard_block", crn_rec.get("zone", ""))).strip()
        crn_cd = str(crn_rec.get("spec_code", crn_rec.get("code", ""))).strip()

        if crn_iid.lower() in _CRN_EMPTY_SENTINELS:
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_MISSING_ID", "missing charger_id"))
            continue
        if crn_iid in crn_seen_keys:
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_DUPLICATE_BATCH_ID", "duplicate charger_id"))
            continue
        if crn_ttl.lower() in _CRN_EMPTY_SENTINELS or crn_zn.lower() in _CRN_EMPTY_SENTINELS or crn_cd.lower() in _CRN_EMPTY_SENTINELS:
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_MISSING_REQUIRED_FIELD", "charger title/zone/code missing"))
            continue

        crn_rtags = crn_rec.get("tags", [])
        if not isinstance(crn_rtags, list) or not [t for t in crn_rtags if str(t).strip()]:
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_EMPTY_TAGS", "charger tags empty"))
            continue
        crn_tags = tuple(str(t).strip() for t in crn_rtags if str(t).strip())

        try:
            crn_mv = float(crn_rec.get("power_kw", crn_rec.get("base_metric", -1.0)))
            crn_sv = float(crn_rec.get("crn_base_score", crn_rec.get("base_score", -1.0)))
            crn_ep = max(1, int(crn_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_INVALID_NUMERIC", "invalid power_kw or score"))
            continue

        if crn_mv < 0.0:
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_NEGATIVE_METRIC", f"power_kw {crn_mv} < 0"))
            continue
        if not (0.0 <= crn_sv <= 1.0):
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_SCORE_OUT_OF_RANGE", f"crn_base_score {crn_sv} out of range"))
            continue

        crn_ws = str(crn_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        crn_we = str(crn_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if crn_we <= crn_ws:
            crn_bad.append(ChargeBayRejectedRow(crn_idx, crn_iid, "CRN_INVALID_WINDOW", "crn_win_end <= crn_win_start"))
            continue

        crn_std_keys = {
            "charger_id", "item_id", "title", "charger_title", "yard_block", "zone",
            "spec_code", "code", "tags", "power_kw", "base_metric",
            "crn_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        crn_meta = dict(crn_rec.get("extra_meta", {})) if isinstance(crn_rec.get("extra_meta"), dict) else {}
        for crn_mk, crn_mv2 in crn_rec.items():
            if crn_mk not in crn_std_keys:
                crn_meta[crn_mk] = crn_mv2

        crn_seen_keys.add(crn_iid)
        crn_ok.append(
            ChargeBayCatalogItem(
                charger_id=crn_iid,
                charger_title=crn_ttl,
                yard_block=crn_zn,
                charger_code=crn_cd,
                crn_tags=crn_tags,
                power_kw=crn_mv,
                crn_base_score=crn_sv,
                charger_exp_pos=crn_ep,
                charger_is_new=bool(crn_rec.get("is_new", False)),
                crn_win_start=crn_ws,
                crn_win_end=crn_we,
                crn_meta=crn_meta,
            )
        )
    return crn_ok, crn_bad


def crn_serialize_catalog(charger_units: Sequence[ChargeBayCatalogItem]) -> str:
    crn_ord = sorted(charger_units, key=lambda x: x.charger_id)
    return json.dumps([it.serialize_crn_item() for it in crn_ord], ensure_ascii=False, sort_keys=True)


def crn_deserialize_catalog(crn_blob: str) -> List[ChargeBayCatalogItem]:
    crn_raw = json.loads(crn_blob)
    crn_out: List[ChargeBayCatalogItem] = []
    for crn_e in crn_raw:
        crn_out.append(
            ChargeBayCatalogItem(
                charger_id=str(crn_e["charger_id"]),
                charger_title=str(crn_e["title"]),
                yard_block=str(crn_e["yard_block"]),
                charger_code=str(crn_e["spec_code"]),
                crn_tags=tuple(crn_e["tags"]),
                power_kw=float(crn_e["power_kw"]),
                crn_base_score=float(crn_e["crn_base_score"]),
                charger_exp_pos=int(crn_e.get("exposure_pos", 1)),
                charger_is_new=bool(crn_e.get("is_new", False)),
                crn_win_start=str(crn_e["window_start"]),
                crn_win_end=str(crn_e["window_end"]),
                crn_meta=dict(crn_e.get("extra_meta", {})),
            )
        )
    return crn_out
