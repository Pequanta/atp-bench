# Match the pinned CPython base used to build the engine virtual environment.
FROM python@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
COPY --from=packages /opt/atp /opt/atp
COPY --from=mork /opt/atp/native/lib /opt/atp/native/lib
ENV PATH=/opt/atp/venv/bin:$PATH TIKTOKEN_CACHE_DIR=/opt/atp/tokenizer-cache \
    PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MORK_LIBRARY=/opt/atp/native/lib/libmork_ffi.so LD_PRELOAD=/opt/atp/native/lib/libmork_ffi.so \
    ATP_WORKBENCH_HOME=/var/lib/atp-bench HOME=/tmp
COPY . /tmp/bench-source/
RUN python -m pip --version >/dev/null 2>&1 || /opt/atp/venv/bin/python -m ensurepip --upgrade
RUN /opt/atp/venv/bin/python -m pip install --no-deps /tmp/bench-source && \
    groupadd --gid 10001 bench && useradd --gid 10001 --uid 10001 --no-create-home bench && \
    install -d -o bench -g bench -m 0700 /var/lib/atp-bench && \
    python -c 'import psycopg, atp_workbench.cli, omegaclaw.workbench_live'
USER 10001:10001
ENTRYPOINT ["atp"]
CMD ["serve"]
