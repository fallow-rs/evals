# The environment of each run. The agent can read this image, so it holds no Fallow
# binary and no study file. The harness adds those only to its own containers.
FROM node:24-bookworm@sha256:94e2ee3f505eff24c7ce2b866a6df9285f9652c42c9beefd1070ec3effc13e1f
ENV CI=1 COREPACK_ENABLE_DOWNLOAD_PROMPT=0 COREPACK_HOME=/opt/corepack
RUN npm install -g --ignore-scripts corepack@0.37.0 bun@1.5.0 oxc-parser@0.165.1 \
    && npm rebuild -g bun \
    && npm install -g @anthropic-ai/claude-code@2.1.358 \
    && corepack enable \
    && mkdir -p /opt/corepack /work \
    && chown -R node:node /opt/corepack /work
USER node
WORKDIR /work
