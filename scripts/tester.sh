#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export AV_TEST_PASSWORD
AV_TEST_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
project="av-recette-$$"
test_stack=(docker compose --project-name "$project" -f compose.recette.yaml)
trap '"${test_stack[@]}" down --remove-orphans' EXIT
"${test_stack[@]}" run --build --rm -T tests
