#!/bin/sh
cd "$(dirname "$0")" || exit 1
# The working database lives outside synced folders: put emanica.db and
# clinical.sqlite in ~/Emanica-data.
if [ -z "$EMANICA_DB" ] && [ -f "$HOME/Emanica-data/emanica.db" ]; then
  EMANICA_DB="$HOME/Emanica-data/emanica.db"; export EMANICA_DB
fi
exec python3 run.py
