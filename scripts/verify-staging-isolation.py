"""Reject unexpected staging Compose resource names and mounts without logging secrets."""
import json
import sys
from urllib.parse import urlsplit

PROJECT = "ape-italia-staging"
VOLUMES = {"pgdata", "evidence", "uploads", "caddy_data"}
MOUNTS = {
    "postgres": {("pgdata", "/var/lib/postgresql/data")},
    "caddy": {("caddy_data", "/data")},
    "api": {("evidence", "/var/lib/ape-italia/evidence"),
            ("uploads", "/var/lib/ape-italia/uploads")},
    "worker": {("evidence", "/var/lib/ape-italia/evidence")},
    "migrate": set(), "web": set(), "clamav": set(),
}


def require(condition):
    if not condition:
        raise ValueError("Unexpected staging resource configuration")


def validate(model):
    require(model.get("name") == PROJECT)
    volumes = model["volumes"]
    require(set(volumes) == VOLUMES)
    for key, volume in volumes.items():
        require(volume.get("name") == f"{PROJECT}_{key}")
        require(not volume.get("external") and not volume.get("driver_opts"))
        require(volume.get("driver") in (None, "", "local"))
    networks = model["networks"]
    require(set(networks) == {"default"})
    network = networks["default"]
    require(network.get("name") == f"{PROJECT}_default")
    require(not network.get("external") and not network.get("driver_opts"))
    require(network.get("driver") in (None, "", "bridge"))
    services = model["services"]
    require(set(services) == set(MOUNTS))
    for name, service in services.items():
        require(not any(service.get(k) for k in (
            "container_name", "network_mode", "volumes_from", "external_links",
            "privileged", "pid", "ipc", "devices", "cap_add")))
        require(set(service.get("networks", {})) == {"default"})
        actual = set()
        binds = 0
        for mount in service.get("volumes", []):
            if mount.get("type") == "volume":
                pair = (mount.get("source"), mount.get("target"))
                require(pair not in actual and not mount.get("volume", {}).get("subpath"))
                actual.add(pair)
            else:
                require(name == "caddy" and mount.get("type") == "bind"
                        and mount.get("target") == "/etc/caddy/Caddyfile"
                        and mount.get("read_only") is True
                        and isinstance(mount.get("source"), str)
                        and mount["source"].startswith("/")
                        and mount["source"].endswith("/deploy/Caddyfile"))
                binds += 1
        require(actual == MOUNTS[name] and binds == int(name == "caddy"))
    postgres = services["postgres"]["environment"]
    require(postgres.get("POSTGRES_USER") == "ape" and postgres.get("POSTGRES_DB") == "ape_italia")
    password = postgres.get("POSTGRES_PASSWORD")
    require(isinstance(password, str) and bool(password))
    for name in ("api", "worker", "migrate"):
        url = services[name]["environment"]["DATABASE_URL"]
        require(url == f"postgresql://ape:{password}@postgres:5432/ape_italia?schema=public")
        parsed = urlsplit(url)
        require(parsed.scheme == "postgresql" and parsed.hostname == "postgres"
                and parsed.port == 5432 and parsed.username == "ape"
                and parsed.path == "/ape_italia" and parsed.query == "schema=public"
                and not parsed.fragment)


def main():
    try:
        validate(json.load(sys.stdin))
    except Exception:
        print("Staging resource isolation rejected; check private staging settings", file=sys.stderr)
        return 1
    print("Staging resource isolation passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
