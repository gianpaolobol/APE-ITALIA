import copy
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

path = Path(__file__).with_name("verify-staging-isolation.py")
spec = importlib.util.spec_from_file_location("guard", path)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def fixture():
    project = "ape-italia-staging"
    db = "postgresql://ape:synthetic@postgres:5432/ape_italia?schema=public"
    mounts = {
        "postgres": [("pgdata", "/var/lib/postgresql/data")],
        "caddy": [("caddy_data", "/data")],
        "api": [("evidence", "/var/lib/ape-italia/evidence"), ("uploads", "/var/lib/ape-italia/uploads")],
        "worker": [("evidence", "/var/lib/ape-italia/evidence")],
        "migrate": [], "web": [], "clamav": [],
    }
    model = {"name": project, "volumes": {k: {"name": f"{project}_{k}"}
             for k in ("pgdata", "evidence", "uploads", "caddy_data")},
             "networks": {"default": {"name": f"{project}_default"}},
             "services": {k: {"networks": {"default": None}, "volumes": [
                 {"type": "volume", "source": source, "target": target}
                 for source, target in values]} for k, values in mounts.items()}}
    model["services"]["caddy"]["volumes"].append({"type": "bind", "source": "/opt/ape-italia-staging/deploy/Caddyfile",
                                                  "target": "/etc/caddy/Caddyfile", "read_only": True})
    model["services"]["postgres"]["environment"] = {"POSTGRES_USER": "ape", "POSTGRES_DB": "ape_italia", "POSTGRES_PASSWORD": "synthetic"}
    for k in ("api", "worker", "migrate"):
        model["services"][k]["environment"] = {"DATABASE_URL": db}
    return model


class GuardTests(unittest.TestCase):
    def test_valid(self):
        guard.validate(fixture())

    def test_reject_resource_overrides(self):
        cases = [
            (("name",), "production"),
            (("name",), "deploy"),
            (("volumes", "pgdata", "name"), "production_pgdata"),
            (("volumes", "evidence", "external"), True),
            (("volumes", "uploads", "driver_opts"), {"device": "/prod"}),
            (("volumes", "caddy_data", "driver"), "remote"),
            (("networks", "default", "name"), "production_default"),
            (("networks", "default", "external"), True),
            (("services", "api", "container_name"), "prod-api"),
            (("services", "api", "network_mode"), "host"),
            (("services", "worker", "networks"), {"prod": None}),
            (("services", "api", "volumes_from"), ["prod-api"]),
            (("services", "postgres", "volumes", 0, "type"), "bind"),
            (("services", "api", "volumes", 0, "source"), "pgdata"),
            (("services", "worker", "volumes", 0, "target"), "/other"),
            (("services", "caddy", "volumes", 1, "read_only"), False),
            (("services", "migrate", "environment", "DATABASE_URL"), "postgresql://ape:synthetic@prod:5432/ape_italia?schema=public"),
            (("services", "api", "environment", "DATABASE_URL"), "postgresql://ape:other@postgres:5432/ape_italia?schema=public"),
        ]
        for keys, value in cases:
            with self.subTest(keys=keys):
                model = fixture()
                parent = model
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = value
                with self.assertRaises(ValueError):
                    guard.validate(model)

    def test_reject_missing_or_additional_resources(self):
        model = fixture()
        del model["services"]["worker"]
        with self.assertRaises(ValueError):
            guard.validate(model)
        model = fixture()
        model["volumes"]["unexpected"] = {"name": "prod"}
        with self.assertRaises(ValueError):
            guard.validate(model)

    def test_cli_redacts_secret(self):
        model = fixture()
        sentinel = "synthetic-sensitive-value-not-a-real-secret"
        model["services"]["postgres"]["environment"]["POSTGRES_PASSWORD"] = sentinel
        run = subprocess.run([sys.executable, str(path)], input=json.dumps(model), text=True, capture_output=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(sentinel, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
