# ChapAlma persistent input archive

This branch is the durable working reference for the three source packages used in the ChapAlma deployment-kit audit.

## Source archives (preserved unchanged from main)
- `chapalma_source_audit.zip` — SHA-256: `444f0e51f05757a41443004dc96092ce574620665d9a8809a645c1c8f469eef1`
- `Downloads.zip` — SHA-256: `c903a261b33d3052f69c5d70ae76c6ae50aebc3fa6ffdfb0ea6c124c3661a1eb`
- `chapalma_update_kit.zip` — SHA-256: `58667399793ced47ac340201385338629a3c20842f4ebd5f55bf5f239d228334`

The three ZIP files already exist at the repository root on the parent `main` commit; this branch preserves them unchanged. Their contents were independently opened and inventoried from the uploaded copies on 2026-12-10.

## Extracted inventory

### chapalma_source_audit.zip
`bot.py`, `config.py`, `database.py`, `export_excel.py`, `file_utils.py`, `handlers.py`, `jobs.py`, `keyboards.py`, `prices.py`, `requirements.txt`, `states.py`.

### Downloads.zip
`handlers.py`, `database.py`, `test_analytics_reporting.py`, `test_analytics_command.py`.

### chapalma_update_kit.zip
- `chapalma_update/README_DEPLOY.md`
- `chapalma_update/deploy.sh`
- `chapalma_update/preflight_check.py`
- `chapalma_update/rollback.sh`
- `chapalma_update/optional/export_excel.py`
- `chapalma_update/optional/jobs.py`
- `chapalma_update/optional/keyboards.py`
- `chapalma_update/new/bot.py`
- `chapalma_update/new/database.py`
- `chapalma_update/new/handlers.py`
- `chapalma_update/new/states.py`

## Integrity notes
The source-audit files' SHA-256 values were checked against the previously recorded production-source fingerprints; the ten Python source files match those fingerprints. The original ZIP archives are retained as immutable inputs. Any future fixes must be made to separate extracted working files on this branch, with tests and a change log; never overwrite the original ZIPs.

## Safety boundary
This archive branch is for review and development only. It is not a production deployment instruction. No VPS, running bot, operational database, secrets, or production configuration are stored or changed by this archive operation.
