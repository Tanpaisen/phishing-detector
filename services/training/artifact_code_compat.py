"""Strict inference-only compatibility for the reviewed functional-layout rename.

No generic hash bypass, source rewriting, manifest update or model migration.
Only complete file hashes of the five reviewed path-only edits are accepted.
LF and CRLF variants are explicitly pinned; unknown edits remain rejected.
"""
import hashlib
from pathlib import Path

LAYOUT_TRANSITIONS = {'train_url_baselines.py': {'before': ['6e72c65ff07992b86269d3d52efb5f2793b9f6a2c67adaecdc61e19dedbad26f', '7232a0ba5c33967eb5ffcf5ef807bad3b77b015fc6b1ffe89c1d5f5e176db2d6'], 'after': ['1eafe5aec05cef723a01c9333d18182e7c51d8de1c8b26eb117b478d887e57a3', '5024eff1c70dbe911ab9731254a8649d61970dfa55a71729c060cb81eb975c6c']}, 'compare_url_char_ngrams_stable.py': {'before': ['9dfe6fef3c6610bca677caf7d45fcc9f9a74da8cb2e44b7287373f9c220aa548', 'b7b172d96c1583554a3d7930cd8d7b967c96bf3f18680d67cdd608d5748784e5'], 'after': ['42dda33c5980bef0ee9330371a0714c643c3056d46aaaded572e914090b48ca2', '50accbc1693014f93d36b2ad9d2ef8cf4bba942d8fedec81fc7c938193258502']}, 'analyze_url_thresholds.py': {'before': ['0ece09a798b8a5ca93c3da9fffc57ce544a01fe17c73df33eeb6ba6d09bc1ec1', '736055b7801f37b9654c3b58ed0144b989e5b7cd8923d90c3d98c0e6478d1809'], 'after': ['93e820152794a7da51bbabacd885208fcb0dac40ab51d8e2220b27695c55ff75', 'e3524347d87a9b0998fa767f53b2a2ea0b67096b00eb3744121e3fc7639b77db']}, 'train_url_feature_experiments.py': {'before': ['293b67339e709f4b7878d3bb172f9fb8a7ac48675393c284be3e2714de0b5be7', '4bf487b41358ee748d72340c6afbb71263f5bcd6eac7a0a888a57ae83e904dd3'], 'after': ['664399e53828d1c4769465f08f6fc64f224e60f4628d3e841f2417d2c21f90a5', 'c1131ad9be2e64643e988a6b79f6a0b4bc5f0e93ae704fa6e562c43cccaa95ad']}, 'evaluate_external_development.py': {'before': ['b862790e4c854ef32f938aab8fe1b820ad57a53eb15b6e6533d1a449287c71fa', 'f9593364215a4ef3d433914d64b2e1f1cd049daadca5aa8897b65761659f5d19'], 'after': ['0927f3d26ab1171266f247691ec9a8f8d79abd087510df339072a7ce93544f2e', 'b0a3c13691dca9e9131b67a9c0154d9582427d5924258b72e26b2d6486222ee9']}}


def code_matches(name, path, expected):
    actual = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if actual == expected:
        return True
    transition = LAYOUT_TRANSITIONS.get(name)
    return bool(transition and expected in transition['before'] and actual in transition['after'])
