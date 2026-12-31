#!/usr/bin/env bash
# Installe de quoi faire réfléchir le bot : Claude (si le secret existe) et un modèle libre gratuit en secours.
MODELE="${MODELE_LOCAL:-gemma4:e4b}"
npm install -g --silent @anthropic-ai/claude-code >/dev/null 2>&1 || echo "Claude Code non installé"
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
curl -sf http://127.0.0.1:11434/api/version >/dev/null || (nohup ollama serve >/dev/null 2>&1 &)
for i in $(seq 60); do curl -sf http://127.0.0.1:11434/api/version >/dev/null && break; sleep 1; done
for i in 1 2 3; do ollama pull "$MODELE" >/dev/null 2>&1 && break; sleep 5; done
ollama list
