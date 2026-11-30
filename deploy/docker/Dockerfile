# Build against the reference runtime containing omegaclaw.workbench.
ARG ENGINE_IMAGE=persistent-atp/receiver:local
FROM ${ENGINE_IMAGE}
USER root
COPY src/atp_workbench /opt/workbench/atp_workbench
ENV PYTHONPATH=/opt/workbench ATP_WORKBENCH_HOME=/var/lib/persistent-atp
RUN install -d -o 10001 -g 10001 -m 0700 /var/lib/persistent-atp && \
    printf '#!/bin/sh\nexec /opt/atp/venv/bin/python -m atp_workbench "$@"\n' > /usr/local/bin/atp && \
    chmod 0755 /usr/local/bin/atp && \
    python -c 'from omegaclaw.workbench import ReferenceTaskHost; from atp_workbench.cli import main'
USER 10001:10001
VOLUME ["/var/lib/persistent-atp"]
ENTRYPOINT ["atp"]
CMD ["serve"]
