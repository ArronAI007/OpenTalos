# AgentRL model releases

AgentRL separates evaluation approval from model publication:

1. Training must complete with an immutable, non-simulated artifact.
2. Automatic or manual regression evaluation must produce per-case results.
3. The persisted regression gate must pass.
4. Publication packages the artifact, signs its manifest and writes a channel pointer.
5. Rollback changes the channel pointer to an older signed release; old releases are retained.

## Regression gate

The default gate rejects simulated results and requires:

- At least one comparable case.
- Candidate delta greater than or equal to `minimum_delta`.
- Pass rate greater than or equal to `minimum_pass_rate`.
- Regression count no greater than `maximum_regressions`.

Training jobs can set `auto_regression`. Once the training worker reports completion, the
control plane starts one evaluation with the selected baseline, candidate and gate. Duplicate
automatic evaluations are prevented by the training-job ID.

## Install registry support

```bash
uv sync --directory agentrl --extra registry
```

The private Ed25519 key is created on first publication with mode `0600`. For production, supply
an externally managed key:

```text
AGENTRL_REGISTRY_SIGNING_KEY=/secure/path/ed25519-private.pem
AGENTRL_REGISTRY_TRUSTED_KEY_SHA256=<sha256-of-public-key-der>
```

The trusted fingerprint is strongly recommended for consumers: a manifest carries a public key,
and pinning its SHA-256 prevents an attacker from replacing both the artifact and self-signed
public key. Keys must not be committed to the repository.

## Local immutable registry

This is the default and requires no remote account:

```text
AGENTRL_MODEL_REGISTRY_BACKEND=local
AGENTRL_MODEL_REGISTRY_DIR=/shared/opentalos/model-registry
```

Layout:

```text
model-registry/
  keys/ed25519-private.pem
  releases/<label>/
    artifact/...
    manifest.json
  channels/production.json
```

Files, or directories as deterministic gzip tarballs, are content-addressed with SHA-256. A
release label is immutable. Publishing the same label with different content fails. The signed
manifest includes the evaluation ID, gate result, artifact digest, file inventory, registry and
channel.

## Hugging Face model repository

Create a model repository and configure:

```text
AGENTRL_MODEL_REGISTRY_BACKEND=huggingface
AGENTRL_HF_REPO_ID=<organization>/<model-repository>
AGENTRL_HF_TOKEN=<write-token>
AGENTRL_REGISTRY_SIGNING_KEY=/secure/path/ed25519-private.pem
```

Publication uploads the signed bundle to `releases/<label>/`, creates the immutable Git tag
`agentrl-<label>`, and updates `channels/<channel>.json`. Consumers should pin either the tag or
the signed artifact digest. Rollback writes a new channel-pointer commit that names an older
signed release; model bytes are not rewritten or deleted.

## Verify and roll back

```text
GET  /model-releases
GET  /model-releases/{label}/verify
POST /model-releases/{label}/activate?channel=production
PATCH /evaluations/{evaluation_id}/release
```

Verification checks the Ed25519 manifest signature and the stored artifact digest. UI controls
are available under **AgentRL -> 评估与发布**.
