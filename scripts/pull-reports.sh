#!/bin/sh
# Copy Penny's daily reports out of the running container into the Obsidian vault (docs/reports).
# Run from the repository root while `docker compose up` is running. Read-only for the container.
set -eu
mkdir -p docs/reports
docker compose cp penny:/app/data/reports/. docs/reports/
echo "Reports copied to docs/reports/ ($(ls docs/reports | grep -c '\.md$') notes)."
