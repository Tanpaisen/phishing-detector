# Compatibility after functional directory rename

The offline inference loader still verifies the externally pinned manifest, artifact files, runtime, model structure and full source inventory. It accepts five explicitly reviewed path-only source changes through `artifact_code_compat.py`. Both old and current full-file SHA-256 values are pinned, including explicit LF/CRLF variants. Unknown source changes and unexpected old hashes fail closed.

This is inference-only compatibility, not a new research evaluation or release approval. Do not modify private artifact manifests or regenerate model files. Historical final evaluation retains its original exact-code requirements.

Run `python -m unittest discover -s services/training/tests -p "test_artifact_code_compat.py" -v`, then repeat the existing pinned offline inference command. Restart the AI service after applying. Node and frontend do not need a rebuild.

Validation uses temporary synthetic artifacts: historical code pins load the same model with identical prediction and threshold; altered pins stop before deserialization. No real final test or holdout is read.
