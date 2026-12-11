"""Settings for every test run: questions asked by tests are stored as source 'test', so they never count as
real use in the monitoring figures, and the API does not load its models at start-up."""

import os

os.environ["NEXUS_TRACE_SOURCE"] = "test"
os.environ.setdefault("NEXUS_API_WARMUP", "0")
os.environ.setdefault("NEXUS_LOG_LEVEL", "CRITICAL")
