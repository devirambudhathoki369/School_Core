"""
The PDF engine: every tool, with no Django in it.

Each job runs in a process of its own (engine/runner.py), started by
pdftools/services/jobs.py. Parsing a file a stranger made is the most dangerous
thing this app does, so a file that crashes or hangs a parser takes its own
process down and nothing else, and that process has no database, no settings
and no secrets in its environment.
"""
