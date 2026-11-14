# Userspace WireGuard -> HTTP proxy (https://github.com/windtf/wireproxy).
# No root on the host, no kernel module, no routing changes: only clients
# that are pointed at this proxy (VK_PROXY) use the tunnel.
FROM alpine:3.20.3

ARG WIREPROXY_VERSION=v1.1.3
ARG TARGETARCH=amd64
# sha256 of the release tarballs, pinned from the release checksums.txt.
ARG SHA256_amd64=e88c1d090740373fc606c1bafd81d9a5eadc642cce5667616e20e9d7a444f51c
ARG SHA256_arm64=370e00bd2167960d1ecd1c3c1439715bbaa94a0a110a2040468670c9af6021b6

RUN set -eu; \
    eval "sha=\$SHA256_${TARGETARCH}"; \
    tarball="wireproxy_linux_${TARGETARCH}.tar.gz"; \
    wget -q "https://github.com/windtf/wireproxy/releases/download/${WIREPROXY_VERSION}/${tarball}"; \
    echo "${sha}  ${tarball}" | sha256sum -c -; \
    tar -xzf "${tarball}" -C /usr/local/bin wireproxy; \
    rm "${tarball}"

COPY wireproxy.conf /etc/wireproxy/wireproxy.conf
# The WireGuard config (with its private key) is mounted at run time, never baked in.
ENTRYPOINT ["/usr/local/bin/wireproxy", "-c", "/etc/wireproxy/wireproxy.conf"]
