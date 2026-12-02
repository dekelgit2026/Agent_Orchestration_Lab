# Can this run locally in n8n for free?
- n8n itself: yes. Self-hosted Community Edition is free under the Sustainable Use License (source-available, no reselling), no execution quota, AI nodes included. Docker is the usual way; plan ~4 GB RAM.
- Model calls: not free. n8n's Anthropic/OpenAI nodes need an API key (pay per token); they do not use your Claude subscription login.
- Free option: a local Ollama model via the Ollama Chat Model node (the one that supports tools with the AI Agent node). Cost: hardware, slower, weaker tool-calling than Claude; expect worse results.
- Connectors: Expedia/eDreams connectors here are Claude connectors; in n8n you would need their APIs/HTTP nodes, which are different integrations to build.
Recommendation: do not use n8n for this lab (second stack, API key anyway). Mapping if needed later: trigger = Webhook/Chat node; orchestrator = AI Agent node; each specialist = AI Agent as tool; validator = Code node (port check_trip.py); trace = Postgres/file node.
