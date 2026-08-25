"""Compatibility shim for the live delta snapshot feature.

This project references ``delta_live_tracker`` from a few routes and scheduler jobs,
including the route in ``flask_app.py`` and the APScheduler job in
``notifications/scheduler.py``. The implementation may be intentionally optional
for some deployments, so this module provides a safe no-op fallback that keeps the
app running when the live delta snapshot feature is unavailable.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


def get_current_live_delta_snapshot() -> Dict[str, Any]:
    """Return a safe empty snapshot structure for dashboards.

    Returns a dictionary shape matching the callers in ``flask_app.py`` and the
    schedulers that expect keys for NIFTY, BANKNIFTY, and SENSEX.
    """
    return {
        "NIFTY": {},
        "BANKNIFTY": {},
        "SENSEX": {},
        "updated_at": None,
    }


def compute_live_delta_snapshot() -> Dict[str, Any]:
    """Compute a live delta snapshot when the feature is enabled.

    This implementation intentionally does not call Kite or any external API. It
    returns the empty snapshot structure to prevent crashes in deployments where
    the full delta tracker is not installed.
    """
    logger.info("delta_live_tracker.compute_live_delta_snapshot: no-op fallback used")
    return get_current_live_delta_snapshot()
