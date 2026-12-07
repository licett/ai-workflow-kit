#!/usr/bin/env bash
set -euo pipefail

ROOTS=("$@")
if [[ ${#ROOTS[@]} -eq 0 ]]; then
  ROOTS=(".")
fi

for root in "${ROOTS[@]}"; do
  echo "== ${root} =="

  paths=(
    "AGENTS.md"
    "CLAUDE.md"
    "README.md"
    "docs/README.md"
    "docs/task/progress.md"
    "docs/task/pitfalls.md"
    "docs/qa/pitfalls.md"
    "pitfalls.md"
    "docs/review/ai-workflow.md"
    "docs/api/openapi.json"
  )

  for rel in "${paths[@]}"; do
    if [[ -e "${root}/${rel}" ]]; then
      echo "${root}/${rel}"
    fi
  done

  if [[ -d "${root}/docs/sprint" ]]; then
    for f in "${root}"/docs/sprint/*.md; do
      [[ -e "$f" ]] && echo "$f"
    done
  fi

  for sub in spec design research; do
    if [[ -d "${root}/docs/${sub}" ]]; then
      echo "${root}/docs/${sub}/"
    fi
  done

  echo
done
