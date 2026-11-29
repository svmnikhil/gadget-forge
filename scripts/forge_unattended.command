#!/bin/bash
# Start one unattended forge of a project in swarm/projects.yaml. The Gadget Forge viewer must be running:
# the forge runs inside it, so it takes its turn with your own conversations.
#   scripts/forge_unattended.command            forges plant-buddy
#   scripts/forge_unattended.command <id>       forges that project
PORT="${GF_PORT:-7610}"
PROJECT="${1:-plant-buddy}"
curl -s -X POST "http://localhost:${PORT}/swarm/forge/${PROJECT}" && echo
echo "Watch it: curl -s http://localhost:${PORT}/swarm/runs"
echo "Results are saved under data/swarm/runs/."
