# Build context is the repository root; bench.sh runs this build.
# Native architecture for local runs. A leaderboard submission needs linux/amd64.
# NODE_IMAGE, NPM_REGISTRY and APT_MIRROR point the build at in-house registries.
ARG NODE_IMAGE=node:22-slim
FROM ${NODE_IMAGE}

ARG BACKEND=claude
ARG CLAUDE_VERSION=2.1.332
ARG OPENCODE_VERSION=1.19.3
# APT_MIRROR replaces http://deb.debian.org (the mirror serves /debian and /debian-security).
ARG APT_MIRROR=
ARG NPM_REGISTRY=
# A secret's content does not invalidate the cache; its hash does.
ARG CA_HASH=
ENV BACKEND=$BACKEND

# The in-house certificate and .npmrc are secrets: the .npmrc never lands in a layer.
RUN --mount=type=secret,id=ca --mount=type=secret,id=npmrc,target=/root/.npmrc \
    set -e; mkdir -p /opt/rb; apt_tls=; \
    if [ -s /run/secrets/ca ]; then \
      cp /run/secrets/ca /opt/rb/ca.pem; chmod 644 /opt/rb/ca.pem; \
      export NODE_EXTRA_CA_CERTS=/opt/rb/ca.pem; apt_tls="-o Acquire::https::CaInfo=/opt/rb/ca.pem"; \
    fi; \
    if [ -n "$APT_MIRROR" ]; then \
      sed -i "s|http://deb.debian.org|$APT_MIRROR|g" /etc/apt/sources.list.d/debian.sources; \
    fi; \
    apt-get $apt_tls update; \
    apt-get $apt_tls install -y --no-install-recommends git ca-certificates jq python3 ripgrep; \
    rm -rf /var/lib/apt/lists/*; \
    if [ -n "$NPM_REGISTRY" ]; then export npm_config_registry="$NPM_REGISTRY"; fi; \
    case "$BACKEND" in \
      claude) npm install -g --no-audit --no-fund "@anthropic-ai/claude-code@$CLAUDE_VERSION" ;; \
      opencode) npm install -g --no-audit --no-fund "opencode-ai@$OPENCODE_VERSION" ;; \
      *) exit 2 ;; \
    esac

# Both tools read ~/.claude/skills. docs/ sits beside it so ../../docs links resolve.
COPY --chown=node:node skills /home/node/.claude/skills
COPY --chown=node:node docs /home/node/.claude/docs
COPY --chown=node:node evals/review-bench/opencode.json /home/node/.config/opencode/opencode.json
COPY evals/review-bench/agent.sh evals/review-bench/report_to_findings.py evals/review-bench/client-config.mjs /opt/rb/

# The container runs under the host user's id (so Linux can write the mounts).
RUN chmod -R a+rwX /home/node
ENV HOME=/home/node
ENV CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
USER node
ENTRYPOINT ["bash", "/opt/rb/agent.sh"]
