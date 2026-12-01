FROM formal
USER root
RUN rmdir /config /artifacts && ln -s /models/release/config /config && \
    ln -s /models/release/artifacts /artifacts && install -d -o maths_ai -g maths_ai /models
COPY deploy/docker/model.py /opt/bench-model.py
USER maths_ai
