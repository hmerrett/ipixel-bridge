# ipixel-bridge in a container. Bluetooth goes through the host's BlueZ over D-Bus, so run it
# with host networking and /run/dbus mounted (see docker-compose.example.yml).
FROM python:3.12-slim

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && rm -rf /src

WORKDIR /data
VOLUME /data
EXPOSE 9616 4048/udp 21324/udp
ENTRYPOINT ["ipixel-bridge"]
CMD ["serve", "--config", "/data/config.toml"]
