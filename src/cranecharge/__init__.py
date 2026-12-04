"""港口电动龙门吊补能推荐后端服务包。"""

from cranecharge.db_store import YardPowerLedger, resolve_crn_db_path
from cranecharge.pipeline import ChargerPlanPipeline
from cranecharge.seed_loader import load_crn_baseline_seed, load_crn_dirty_bundle

PACKAGE_NAME = "cranecharge"
SERVICE_TITLE = "港口电动龙门吊补能推荐"
DEFAULT_PORT = 18249
DEFAULT_ENDPOINT = "/api/v1/chargers"
METRIC_FIELD = "power_kw"
METRIC_UNIT = "kW"
ALT_METRIC_UNIT = "kWh_15m"
ZONE_FIELD = "yard_block"
ARCHETYPE_MODE = "feature_bridge"
RESULT_COLLECTION_KEY = "charger_options"


def describe_crn_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "YardPowerLedger",
    "ChargerPlanPipeline",
    "describe_crn_package",
    "load_crn_baseline_seed",
    "load_crn_dirty_bundle",
    "resolve_crn_db_path",
]
