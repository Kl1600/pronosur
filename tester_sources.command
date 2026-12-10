#!/bin/bash
cd "$(dirname "$0")"
echo "Test de toutes les sources (actu, pronostics, calendriers)… 1 à 2 minutes."
echo ""
if [ -x ./venv/bin/python ]; then PY=./venv/bin/python; else PY=python3; fi
$PY tester_sources.py
echo ""
read -p "Appuie sur Entrée pour fermer..."
