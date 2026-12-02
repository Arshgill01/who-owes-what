@AGENTS.md

## Claude Code notes

- The developer laptop has 8 GB RAM: do not start model servers, Docker or large downloads locally.
  Use the VM (`scripts/vm/tunnel.sh`) or SIE Serverless.
- Prefer `uv run …` for every Python command; don't install packages globally.
- Before spending SIE credits on a batch, check `.cache/sie` would not already cover it, and say how many
  calls the run will make.
