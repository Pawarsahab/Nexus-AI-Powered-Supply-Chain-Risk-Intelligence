# Data download instructions

All public data is downloaded by one script; no account or API key is needed for the primary dataset.

## Prerequisites

- Python 3.11 or newer (developed on 3.14)
- About 200 MB free disk space

## Steps (PowerShell, from the repository root)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-data.txt
python scripts/download_data.py dataco
```

Expected output: two `saved ...` log lines, and these files:

| File | Size | SHA-256 |
| --- | --- | --- |
| `data/raw/dataco/DataCoSupplyChainDataset.csv` | 95,910,149 bytes | `fa6d022e...480aa6` |
| `data/raw/dataco/DescriptionDataCoSupplyChain.csv` | 3,444 bytes | `9828e346...566c4b` |
| `data/raw/dataco/_manifest.json` | small | download record (time, URLs, hashes) |

Full hashes are pinned in `configs/datasets.yaml`. The script refuses a file whose hash does not match, and it skips files that are already present with the right hash, so it is safe to re-run.

The clickstream file `tokenized_access_logs.csv` is not downloaded: it has no shipment, supplier or inventory content and no key to join to orders.

## Optional sources

| Dataset | How | Status |
| --- | --- | --- |
| USAID SCMS shipment pricing | `python scripts/download_data.py usaid_scms` | Official host did not resolve on 2026-12-07. If you have the CSV, save it as `data/raw/usaid_scms/SCMS_Delivery_History_Dataset.csv`. |
| Olist | Download manually from Kaggle (needs your Kaggle login) and unzip into `data/raw/olist/` | Not needed for the MVP. |

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `SHA-256 mismatch` | The download was cut off or the source changed. Delete the `.part` file and re-run. If it persists, the publisher changed the file: profile it and update the hash deliberately. |
| `getaddrinfo failed` / timeout | Network or DNS issue, or a proxy. Retry, or download the file in a browser from the landing page in `configs/datasets.yaml` and place it in `data/raw/<dataset>/`. |
| `UnicodeDecodeError` when reading the CSV yourself | The file is Latin-1, not UTF-8. Use `encoding="latin-1"`. |

`data/raw/` is git-ignored: raw files are never committed, only the script and the pinned hashes.

## Licence and attribution

DataCo is licensed CC BY 4.0. Cite: Constante, Fabian; Silva, Fernando; Pereira, António (2019), "DataCo SMART SUPPLY CHAIN FOR BIG DATA ANALYSIS", Mendeley Data, V5, doi: 10.17632/8gx2fvg2k6.5. NEXUS changes the data (renaming, cleaning, dropping personal fields) and adds clearly labelled synthetic tables; it is not endorsed by the authors.
