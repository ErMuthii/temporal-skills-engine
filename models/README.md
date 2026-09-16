# Model artifacts

Store model manifests and evaluation metrics in Git. Store binary artifacts in
an external artifact store or recreate them from a documented training run.

- `manifests/`: model name, version, features, training-data manifest and hash
- `metrics/`: experiment and evaluation results
- `artifacts/`: generated binaries; ignored by Git

Do not treat an exploratory notebook result as a released model. A release must
have a reproducible training command, metrics and a versioned manifest.
