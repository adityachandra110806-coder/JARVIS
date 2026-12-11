# JARVIS sandbox image (roadmap WP-04, owner Decision 40).
#
# Model-written code and approved test runs execute in a throw-away container made from this
# image by jarvis_platform/sandbox/docker.py. The restrictions (no network, read-only root,
# one bind mount, no capabilities, non-root uid, pids/memory/cpu limits) are applied by the
# runner's `run` flags, not by this file. This image only supplies the toolchain.
#
# Kept minimal on purpose: Python and pytest, nothing else. No shell tools are added, no
# compiler, no curl/wget/git, no sudo, no container engine client.
#
# Build (inside the WSL2 distro, see README.md; needs network once, at build time only):
#   docker build -t jarvis-sandbox:py312 deploy/sandbox
#
# Base image digest-pinned 2026-12-11 (REVIEW-wp04 F12). The digest is the multi-arch index
# digest of python:3.12-slim read from registry-1.docker.io on 2026-12-11 (the value
# `docker image inspect --format '{{index .RepoDigests 0}}'` reports); its linux/amd64 manifest is
# sha256:4a68d3169325c47e1bafbb86425220f03fbdff6f079a419e8d39407183288217. Review pending.
# pip installs from requirements-sandbox.txt with --require-hashes (hash-locked 2026-12-11).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# pytest is the only extra package: it is what the approved `python -m pytest` step runs.
# Pinned (pytest==8.3.4) and hash-locked with its dependencies so a rebuild gives the same toolchain.
COPY requirements-sandbox.txt /tmp/requirements-sandbox.txt
RUN pip install --no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all: -r /tmp/requirements-sandbox.txt \
    && rm /tmp/requirements-sandbox.txt \
    && groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin sandbox \
    && mkdir /work && chown 10001:10001 /work

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    HOME=/tmp

# The runner always passes --user explicitly; this default is the fallback, never root.
USER 10001:10001
WORKDIR /work
CMD ["python", "--version"]
