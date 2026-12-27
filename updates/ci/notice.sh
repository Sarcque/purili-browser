#!/bin/bash
# Collects notices from purili-watch for the report job.
set -euo pipefail
cat >> "${PURILI_NOTICES:?}"
