"""Shared feature switch for the isolated discovery and playback experiment."""
import os


def demand_driven() -> bool:
    return os.environ.get("NEATIE_DEMAND_DRIVEN") == "1"
