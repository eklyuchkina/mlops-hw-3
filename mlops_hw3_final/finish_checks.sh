#!/usr/bin/env bash
# Run from the project directory on macOS/Linux. Does not read or print API keys.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results/final_checks
# Repeated tool and vector search failure use an in-process stub, not OpenAI.
docker compose exec -T agent python - < tools/runtime_checks.py
# Recreate just the agent; DB, support and existing history remain intact.
# The .env file is not modified. The baseline default in .env must be retained.
override=$(mktemp "${TMPDIR:-/tmp}/nimbus-release.XXXXXX")
restore() {
  rm -f "$override"
  docker compose up -d --force-recreate --wait agent
}
trap restore EXIT
printf 'services:\n  agent:\n    environment:\n      AGENT_CONFIG: candidate\n' > "$override"
docker compose up -d --force-recreate --wait agent
docker compose exec -T agent python - baseline_before baseline-v1 < tools/release_probe.py
docker compose -f compose.yaml -f "$override" up -d --force-recreate --wait agent
docker compose exec -T agent python - candidate candidate-v1 < tools/release_probe.py
docker compose up -d --force-recreate --wait agent
docker compose exec -T agent python - baseline_after baseline-v1 < tools/release_probe.py
rm -f "$override"
trap - EXIT
printf '\nRuntime checks and rollback completed. Evidence: results/final_checks/\n'
