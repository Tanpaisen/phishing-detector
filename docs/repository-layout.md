# Repository layout

- `apps/api`: Node.js API and gateway tests.
- `services/ai`: Python inspection and research inference.
- `services/training`: offline training, evaluation, and synthetic tests. Module names remain stable for serialized model compatibility.
- `packages`: shared Python code and API contracts.
- `database/design/schema.sql`: design DDL, not an applied migration.
- `scripts`: operational and validation commands grouped by function.
- `docs`: design, experiment protocols and reference reports grouped by function.

## Migration

No model, threshold, token, database or external data directory is changed. JSON protocol/report/manifest bytes are unchanged. Historical stage names inside metadata are retained intentionally. Do not rewrite old manifests or repeat final evaluation. Existing running services must be restarted with the new script paths.

- `docs/g0` → `docs/system-design`
- `docs/g1` → `docs/url-dataset`
- `docs/g1-2` → `docs/url-baselines`
- `docs/g1-3` → `docs/baseline-diagnostics`
- `docs/g1-4` → `docs/external-data-review`
- `docs/g1-5` → `docs/external-evaluation`
- `docs/g1-6` → `docs/multisource-training`
- `docs/g1-7` → `docs/multisource-diagnostics`
- `docs/g1-8` → `docs/feature-experiments`
- `docs/g1-9` → `docs/threshold-analysis`
- `docs/g1-10` → `docs/inspection-performance`
- `docs/g1-11` → `docs/lightgbm-comparison`
- `docs/g1-12` → `docs/feature-collision-audit`
- `docs/g1-13` → `docs/character-models`
- `docs/g1-13-audit` → `docs/vocabulary-audit`
- `docs/g1-13-v2` → `docs/stable-character-models`
- `docs/g1-14` → `docs/evaluation-plan`
- `docs/g1-15` → `docs/model-artifacts`
- `docs/g1-16` → `docs/final-evaluation`
- `docs/g1-17` → `docs/research-policy`
- `docs/g1-18` → `docs/offline-inference`
- `docs/g1-19` → `docs/research-serving`
- `docs/g1-20` → `docs/research-performance`
- `docs/g1-21` → `docs/inference-queue`
- `scripts/g0` → `scripts/design-validation`
- `scripts/g1` → `scripts/url-dataset`
- `scripts/g1_4` → `scripts/data-review`
- `scripts/g1_10` → `scripts/inspection-performance`
- `scripts/g1_19` → `scripts/research-serving`
- `scripts/g1_20` → `scripts/research-performance`
- `database/design/g0-schema.sql` → `database/design/schema.sql`
