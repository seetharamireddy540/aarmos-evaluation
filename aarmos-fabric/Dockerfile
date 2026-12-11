# Unsigned private Fabric release candidate. The verified Linux package is copied unchanged.
ARG BASE=docker.io/library/node:22-alpine@sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914
FROM ${BASE}

RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
           /opt/yarn-v* /usr/local/bin/yarn /usr/local/bin/yarnpkg

LABEL org.opencontainers.image.title="Aarmos Fabric first-use candidate" \
      org.opencontainers.image.vendor="Aarmatix LLC" \
      org.opencontainers.image.licenses="LicenseRef-Aarmos-Proprietary" \
      org.opencontainers.image.description="Unsigned private Fabric candidate; local pairing, preparation, review and activation controls."

RUN addgroup -g 10001 -S aarmos && adduser -u 10001 -S -G aarmos -h /home/aarmos aarmos
COPY package/ /opt/aarmos/
RUN mkdir -p /workspace /home/aarmos && chown -R 10001:10001 /workspace /home/aarmos

ENV HOME=/home/aarmos \
    AARMOS_HOME=/workspace/.aarmos \
    AARMOS_TELEMETRY=off \
    AARMOS_FABRIC_CONTAINER=1 \
    NO_COLOR=1

USER 10001:10001
WORKDIR /workspace
STOPSIGNAL SIGTERM
ENTRYPOINT ["/opt/aarmos/bin/fabric-start"]
