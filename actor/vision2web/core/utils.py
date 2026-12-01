"""Utility functions for Vision2Web."""

from typing import Dict, List, Optional


AUTO_COMPACT_WINDOW_MIN = 100_000
AUTO_COMPACT_WINDOW_MAX = 1_000_000


def build_claude_code_env(
    base_url: Optional[str],
    api_key: Optional[str],
    model: str,
    context_window: int = 200_000,
    reasoning_effort: str = "high",
    max_output_tokens: int = 64000,
) -> Dict[str, str]:
    """Build the environment variables for running Claude Code CLI.

    Shared by the inference adapter and the functional-test runner so that
    Claude Code is invoked with an identical environment in both phases.

    Args:
        base_url: Anthropic-compatible API base URL (e.g. LiteLLM proxy).
        api_key: Auth token for the API.
        model: Model identifier; routed to every Claude tier so any internal
               model selection resolves to the target evaluation model.
        context_window: The evaluated model's real context window, in tokens.
               Pins auto-compact explicitly - see the note below. Must be
               within [100_000, 1_000_000]; Claude Code rejects values outside
               that range and would silently fall back to not compacting.

    Returns:
        Mapping of environment variable name to value. Keys whose value is
        None are omitted.
    """
    if not AUTO_COMPACT_WINDOW_MIN <= context_window <= AUTO_COMPACT_WINDOW_MAX:
        raise ValueError(
            f"context_window must be within "
            f"[{AUTO_COMPACT_WINDOW_MIN}, {AUTO_COMPACT_WINDOW_MAX}], "
            f"got {context_window}"
        )

    env_vars = {
        'ANTHROPIC_BASE_URL': base_url,
        'ANTHROPIC_AUTH_TOKEN': api_key,
        'IS_SANDBOX': '1',
        'CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS': '1',
        'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
        "CLAUDE_STREAM_IDLE_TIMEOUT_MS": 3600000,
        'ANTHROPIC_MODEL': model,
        'ANTHROPIC_DEFAULT_HAIKU_MODEL': model,
        'ANTHROPIC_DEFAULT_SONNET_MODEL': model,
        'ANTHROPIC_DEFAULT_OPUS_MODEL': model,
        'CLAUDE_CODE_EFFORT_LEVEL': reasoning_effort,
        'CLAUDE_CODE_MAX_OUTPUT_TOKENS': str(max_output_tokens),

        # Auto-compact must be pinned explicitly for the models evaluated here.
        # Claude Code resolves its auto-compact window through a precedence
        # chain (env > settings > server-pushed clientdata > a hardcoded
        # known-model set) and only *enforces* the window when one of those
        # supplies it. An evaluation model name like `glm-5.3v-sft` matches no
        # catalog entry and no known-model set, and this harness has no
        # Anthropic login (plus CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1), so
        # no clientdata arrives either. Every source comes up empty, the window
        # resolves as "unenforced", and the proactive compaction check returns
        # early without ever reading the token count - sessions then grow until
        # the API itself rejects them. Observed on claude-code 2.1.221:
        # glm-5.3v-sft reached 260K input tokens with zero compact events.
        'CLAUDE_CODE_AUTO_COMPACT_WINDOW': str(context_window),

        # The window above is additionally clamped to the context window Claude
        # Code *assumes* for the model, which defaults to 200K for anything it
        # does not recognize. Raising that assumption is what lets a
        # context_window above 200K take effect. Only honoured for model names
        # that do not start with `claude-`, which is exactly the third-party
        # case here; it is ignored (harmlessly) for real Claude models, whose
        # window comes from the baked-in catalog instead.
        'CLAUDE_CODE_MAX_CONTEXT_TOKENS': str(context_window),
    }
    return {k: v for k, v in env_vars.items() if v is not None}


def docker_env_flags(env: Dict[str, str]) -> List[str]:
    """Expand an env mapping into ``docker exec``/``docker run`` -e flags."""
    flags: List[str] = []
    for key, value in env.items():
        if value is not None:
            flags.extend(["-e", f"{key}={value}"])
    return flags
