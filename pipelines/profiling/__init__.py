"""Dataset profiling for NEXUS Phase 2 (data understanding).

generic.py  dataset-agnostic checks: column profile, missing values, duplicates,
            IQR outliers, functional dependencies, exact-equality of columns.
dataco.py   DataCo-specific loading and business-rule checks.
report.py   renders profile results to Markdown.
"""
