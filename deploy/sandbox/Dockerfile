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
# PIN-PENDING (REVIEW-wp04 F12): the base image below is NOT digest-pinned. The builder host had
# no network and no engine, so no digest could be recorded. BEFORE the first real build:
#   docker pull python:3.12-slim
#   docker image inspect --format '{{index .RepoDigests 0}}' python:3.12-slim
# then change the FROM line to  python:3.12-slim@sha256:<that digest>,  record the digest in the
# host review, and delete this PIN-PENDING block (both in one change). While this marker is
# here, tests/test_sandbox_validation_docker.py::test_sandbox_base_image_is_digest_pinned FAILS
# on any host that has a usable engine, so an unpinned image cannot pass host validation.
# Also still open: `pip install` below has no --require-hashes (needs the wheel hashes, network).
FROM python:3.12-slim

# pytest is the only extra package: it is what the approved `python -m pytest` step runs.
# Pinned so a rebuild gives the same toolchain.
RUN pip install --no-cache-dir --disable-pip-version-check "pytest==8.3.4" \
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
