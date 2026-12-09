FROM formal
USER root
RUN rmdir /config /artifacts && ln -s /models/release/config /config && \
    ln -s /models/release/artifacts /artifacts && install -d -o maths_ai -g maths_ai /models /assets
COPY --from=frozen_native --chown=maths_ai:maths_ai /opt/atp/native/pantograph/ /opt/atp/native/pantograph/
# Both backends use the same Mathlib commit. Share its compiled libraries while
# giving the frozen runtime the clean Git checkout it uses to verify provenance.
COPY --from=frozen_native /opt/atp/native/mathlib/.git/ /opt/atp/native/mathlib/.git/
RUN git -C /opt/atp/native/mathlib checkout-index --all && \
    ln -s /opt/mathlib4/.lake /opt/atp/native/mathlib/.lake && \
    git config --system --add safe.directory /opt/atp/native/mathlib
COPY --from=engine_deploy provider-runtime.py runtime-manifest.json config/frozen-runtime.json /opt/atp/config/
# Backport frozen checkpoint validation from provider 2f898c2 and allow the
# native preflight to use the configured worker startup timeout.
RUN --mount=source=deploy/docker/frozen-checkpoint.patch,target=/tmp/frozen-checkpoint.patch \
    git -C /workspace apply /tmp/frozen-checkpoint.patch
RUN --mount=from=provider_docker,target=/provider-docker python - <<'PY'
import json
from pathlib import Path

source = Path("/provider-docker")
config = Path("/opt/atp/config")
registry = json.loads((source / "formal-mcts/formal_deployments.json").read_text())
alternatives = json.loads((source / "config/formal_deployments.json").read_text())
registry["deployments"]["accepted-gnn-frozen"] = alternatives["deployments"]["accepted-gnn-frozen"]
registry["deployments"]["accepted-gnn-frozen"]["model"]["tactic_model_artifact"] = (
    "sha256:741de332ab456edb0168a5eb6be6db114390b1498feefe1aefd010075cb93b8c"
)
(config / "formal-deployments.json").write_text(json.dumps(registry))

service = json.loads((source / "config/frozen_service.example.json").read_text())
service["rl_config"] = "frozen-runtime.json"
(config / "frozen-service.json").write_text(json.dumps(service))
PY
COPY deploy/docker/model.py /opt/bench-model.py
USER maths_ai
