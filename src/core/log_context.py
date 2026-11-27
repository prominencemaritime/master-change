# src/core/log_context.py
"""
Tags log lines with the data source (database) of the alert run that produced them.

BaseAlert.run() sets current_source for the duration of a run. SourceFilter,
attached to the log handlers in main.setup_logging(), adds the tag to every
record, including records from shared modules (email sender, tracker,
database code) that do not know which database they are serving.
"""
import contextvars
import logging

current_source: contextvars.ContextVar[str] = contextvars.ContextVar('current_source', default='')


class SourceFilter(logging.Filter):
    """Adds record.source_tag: '[name] ' during an alert run, '' otherwise."""

    def filter(self, record: logging.LogRecord) -> bool:
        source = current_source.get()
        record.source_tag = f"[{source}] " if source else ''
        return True
