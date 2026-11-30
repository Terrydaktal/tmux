"""Expose the shared generation/counter contracts to this project's pytest suite."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("history_contracts", Path(__file__).with_name("test-history-versioning.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
HistoryVersionTests = module.HistoryVersionTests
