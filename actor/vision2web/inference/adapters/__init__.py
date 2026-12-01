"""Claude Code adapter for the Level-1 experiment."""
from vision2web.inference.adapters.base import BaseAdapter
from vision2web.inference.adapters.claude_code import ClaudeCodeAdapter


def get_adapter(framework, **options) -> BaseAdapter:
    if framework != "claude_code":
        raise ValueError(f"Level-1 inference requires claude_code, got {framework}")
    return ClaudeCodeAdapter(**options)


__all__ = ["BaseAdapter", "ClaudeCodeAdapter", "get_adapter"]
