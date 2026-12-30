# Same PostgreSQL major version, data layout and entrypoint as the previous image.
FROM postgres:17-alpine

# Refresh fixed Alpine packages. The upstream privilege-drop helper is a Go binary
# with reported stdlib findings; use Alpine's minimal signed su-exec package instead.
RUN apk upgrade --no-cache && \
    apk add --no-cache su-exec && \
    grep -q 'exec gosu postgres' /usr/local/bin/docker-entrypoint.sh && \
    sed -i 's/exec gosu postgres/exec su-exec postgres/' /usr/local/bin/docker-entrypoint.sh && \
    ! grep -q 'gosu postgres' /usr/local/bin/docker-entrypoint.sh && \
    rm -f /usr/local/bin/gosu && \
    test "$(su-exec postgres id -u)" = "$(id -u postgres)"
