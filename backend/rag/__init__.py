"""Framework-independent RAG core.

Nothing in this package imports Django, so chunking, prompting, pricing and the
provider adapters can be unit-tested (and reused) without a database.
"""
