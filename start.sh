#!/bin/bash
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
    echo "First run — installing dependencies..."
    bash install.sh
fi

source .venv/bin/activate

# Start the local web UI (opens the browser automatically)
exec python run.py "$@"
