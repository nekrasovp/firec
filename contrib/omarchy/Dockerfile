# syntax=docker/dockerfile:1

FROM ghcr.io/jqlang/jq:1.8.1@sha256:4f34c6d23f4b1372ac789752cc955dc67c2ae177eb1b5860b75cdc5091ce6f91 AS jq

# Arch is Omarchy's base distribution. The digest keeps the gate's toolchain
# baseline stable while the Omarchy validator below is pinned independently.
FROM docker.io/library/archlinux:base-devel@sha256:4ae23828f35c51930f5c86bb48832100e371907cd9762bd1a1ff5dcee6dae062

ARG OMARCHY_REVISION=7efcaf1359c8d35720708692a5b4d3c2297a2489
ARG OMARCHY_VALIDATOR_SHA256=b6f6aba33a329a5ccd339050fbb2ce82272b791dd1f0d6a28c1837caa035b8c4

COPY --from=jq /jq /usr/local/bin/jq

ADD --checksum=sha256:${OMARCHY_VALIDATOR_SHA256} \
    https://raw.githubusercontent.com/omacom/omarchy/${OMARCHY_REVISION}/bin/omarchy-plugin-validate \
    /usr/local/bin/omarchy-plugin-validate

RUN chmod 0755 /usr/local/bin/omarchy-plugin-validate \
    && groupadd --gid 10001 firec \
    && useradd --uid 10001 --gid firec --create-home firec \
    && install -d --owner firec --group firec /workspace

WORKDIR /workspace
COPY --chown=firec:firec . .

USER firec
ENV CFLAGS="-O2 -std=c11 -Wall -Wextra -Wpedantic -Werror" \
    OMARCHY_PLUGIN_VALIDATE=/usr/local/bin/omarchy-plugin-validate \
    PYTHONDONTWRITEBYTECODE=1

# Validate the exact clean-checkout layout before producing any build output.
# Compile into the image so the runtime gate can use a read-only root filesystem.
RUN /usr/local/bin/omarchy-plugin-validate . \
    && make clean \
    && make fire

CMD ["make", "test-omarchy"]
