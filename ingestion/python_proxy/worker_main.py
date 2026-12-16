from __future__ import annotations

import os
import sys
import time
import traceback

from auralis_backend.recommend.maintenance_runtime import (
    run_recommendation_worker_forever,
)
from auralis_backend.runtime_context import resolve_server
from auralis_backend.storage.postgres import ensure_backend_schema


def main() -> int:
    if sys.platform == "linux":
        try:
            # Yield CPU to interactive requests when both processes are runnable.
            os.nice(max(0, 5 - os.nice(0)))
        except OSError:
            print("Could not lower recommendation worker CPU priority", file=sys.stderr)
    server = resolve_server()
    ensure_backend_schema()
    print("Auralis Recommendation Worker")
    print(
        "scheduler="
        f"{'enabled' if server.RECOMMENDATION_ENABLE_SCHEDULER else 'disabled'} "
        f"external={'1' if server.RECOMMENDATION_EXTERNAL_WORKER else '0'} "
        f"sync={server.RECOMMENDATION_SYNC_INTERVAL_SECONDS}s "
        f"train={server.RECOMMENDATION_TRAIN_INTERVAL_SECONDS}s "
        f"eval={server.RECOMMENDATION_EXPERIMENT_EVAL_INTERVAL_SECONDS}s"
    )
    try:
        run_recommendation_worker_forever()
    except KeyboardInterrupt:
        print("Recommendation worker stopped")
        return 0
    except Exception:
        traceback.print_exc()
        time.sleep(1)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
