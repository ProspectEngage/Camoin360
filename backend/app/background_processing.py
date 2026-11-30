"""Validated unattended-work policy. Explicit user actions are not background work.

Process environment wins over dotenv (loaded by entry points). Explicit switches
win over profile defaults, but a false global switch vetoes every child switch.
Read on demand so workers, web startup, and request handlers use the same policy.
"""
import os
from dataclasses import dataclass
from typing import Mapping


SWITCHES = (
    "BACKGROUND_PROCESSING_ENABLED", "NEWSLETTER_SCHEDULER_ENABLED",
    "AUTO_CACHE_REFRESH_ENABLED", "AUTOMATIC_ENRICHMENT_ENABLED",
    "FRONTEND_POLLING_ENABLED",
)
LEGACY_SCHEDULE = {
    "discovery_seconds": 120, "today_seconds": 180, "total_seconds": 3600,
    "reconcile_seconds": 21600, "data_health_seconds": 1800,
}
OPTIMIZED_SCHEDULE = {
    "discovery_seconds": 900, "today_seconds": 3600, "total_seconds": 86400,
    "reconcile_seconds": 86400, "data_health_seconds": 86400,
}


def _boolean(env, name, default):
    value = env.get(name)
    if value is None:
        return default
    if value.strip().lower() not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value.strip().lower() == "true"


@dataclass(frozen=True)
class BackgroundProcessingConfig:
    profile: str
    enabled: bool
    newsletter_scheduler: bool
    auto_cache_refresh: bool
    automatic_enrichment: bool
    frontend_polling: bool

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None):
        env = os.environ if env is None else env
        profile = env.get("BACKGROUND_PROCESSING_PROFILE", "production").strip().lower()
        if profile not in {"production", "testing", "optimized"}:
            raise ValueError("BACKGROUND_PROCESSING_PROFILE must be production, testing or optimized")
        default = profile != "testing"
        # Parse all switches even under a global veto: bad configuration must fail.
        values = [_boolean(env, name, default) for name in SWITCHES]
        enabled = values[0]
        return cls(profile, enabled, *(enabled and value for value in values[1:]))

    @property
    def schedule_defaults(self):
        return dict(OPTIMIZED_SCHEDULE if self.profile == "optimized" else LEGACY_SCHEDULE)

    def public_settings(self):
        return {"profile": self.profile, "background_processing_enabled": self.enabled,
                "auto_cache_refresh_enabled": self.auto_cache_refresh,
                "frontend_polling_enabled": self.frontend_polling}


def background_config():
    from dataclasses import replace
    from .refresh_limits import READ_ONLY_REPORT
    config = BackgroundProcessingConfig.from_env()
    return replace(config, auto_cache_refresh=False) if READ_ONLY_REPORT.get() else config


def maintenance_cadence(name):
    bounds = {"discovery_seconds": (60, 3600), "today_seconds": (120, 3600),
              "total_seconds": (1800, 86400), "reconcile_seconds": (3600, 604800),
              "data_health_seconds": (900, 86400)}
    variable = f"MAINTENANCE_{name.upper()}"
    try:
        value = int(os.getenv(variable, str(background_config().schedule_defaults[name])))
        low, high = bounds[name]
        if not low <= value <= high:
            raise ValueError
        return value
    except (ValueError, TypeError):
        raise ValueError(f"Invalid {variable}") from None


def automatic_refresh_allowed(manual=False):
    return manual or background_config().auto_cache_refresh


def saved_report_or_none(data, *, manual=False):
    """Keep memory-only reports readable without silently reloading history.

    None means the caller may load. Missing data is distinct from an empty report.
    No new durable cache or report schema is introduced in this phase.
    """
    if automatic_refresh_allowed(manual):
        return None
    if data is None:
        from fastapi import HTTPException
        raise HTTPException(409, "No saved report is available. Automatic refresh is disabled; select Refresh to load data.")
    return {**data, "warning": "Automatic refresh is disabled. Showing saved data, which may be stale.",
            "automatic_refresh_enabled": False}
