"""
demo_seed.py
------------
Creates a realistic mix of Docker volumes for demo / hackathon purposes.

  python demo_seed.py seed    # create volumes
  python demo_seed.py clean   # remove all seeded volumes
"""

import sys
import docker

VOLUMES = [
    # Clearly stale (dangling, no containers)
    {"name": "old-postgres-data",       "labels": {}},
    {"name": "test-redis-cache",        "labels": {}},
    {"name": "tmp-build-artifacts",     "labels": {}},
    {"name": "ci-runner-workspace-1",   "labels": {}},
    {"name": "ci-runner-workspace-2",   "labels": {}},
    {"name": "dev-mysql-data",          "labels": {}},
    {"name": "debug-app-logs",          "labels": {}},
    # Labelled but still dangling
    {"name": "legacy-elasticsearch",    "labels": {"project": "search-v1", "env": "staging"}},
    {"name": "abandoned-kafka-data",    "labels": {"project": "events", "team": "backend"}},
    # Plausibly legitimate (have labels that look managed)
    {"name": "prod-mongo-primary",      "labels": {"env": "production", "managed": "true"}},
    {"name": "grafana-dashboards",      "labels": {"env": "production", "managed": "true"}},
]

def seed():
    client = docker.from_env()
    for spec in VOLUMES:
        try:
            client.volumes.create(name=spec["name"], labels=spec["labels"])
            print(f"  ✓ Created: {spec['name']}")
        except docker.errors.APIError as e:
            print(f"  ✗ Skipped {spec['name']}: {e.explanation}")
    print(f"\nSeeded {len(VOLUMES)} volumes. Run `python demo_seed.py clean` to remove them.")

def clean():
    client = docker.from_env()
    names = [v["name"] for v in VOLUMES]
    for name in names:
        try:
            vol = client.volumes.get(name)
            vol.remove()
            print(f"  ✓ Removed: {name}")
        except docker.errors.NotFound:
            print(f"  – Not found: {name}")
        except docker.errors.APIError as e:
            print(f"  ✗ Error removing {name}: {e.explanation}")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "seed"
    if cmd == "seed":
        seed()
    elif cmd == "clean":
        clean()
    else:
        print("Usage: python demo_seed.py [seed|clean]")
