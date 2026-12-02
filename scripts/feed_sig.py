#!/usr/bin/env python3
"""Print a hash of a feed with every timestamp field removed (for skip-if-unchanged)."""
import hashlib, json, sys

DROP = {"generated_ts", "generated_ct", "last_active_ts", "ts"}


def strip(v):
    if isinstance(v, dict):
        return {k: strip(x) for k, x in v.items() if k not in DROP}
    if isinstance(v, list):
        return [strip(x) for x in v]
    return v


try:
    with open(sys.argv[1], "rb") as f:
        print(hashlib.sha256(json.dumps(strip(json.load(f)), sort_keys=True).encode()).hexdigest())
except (OSError, ValueError, IndexError):
    print("none")
