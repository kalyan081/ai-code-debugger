"""
llm_reviewer.py — Ollama-Powered Code Review Pipeline

Takes raw Python source and AST findings (from ast_analyzer) and runs a
two-stage prompt pipeline through a local Ollama model (e.g. codellama):

  Stage 1 — Chain-of-Thought analysis of each issue
  Stage 2 — Structured JSON output with severity-ranked comments

Features:
  • Runs 100% locally via Ollama — no API keys, no cost
  • Automatic token-aware chunking at function boundaries (>4 000 tokens)
  • Retry logic via tenacity (max 3 attempts, exponential backoff)
  • Clean JSON array output ready for the FastAPI layer

Requires: openai>=1.0, tenacity, tiktoken, Ollama running locally
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
from typing import Any

import openai
import tiktoken
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

# ── configuration ────────────────────────────────────────────────────

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
MODEL = os.getenv("OLLAMA_MODEL", "codellama")
MAX_CHUNK_TOKENS = int(os.getenv("MAX_CHUNK_TOKENS", "4000"))

_client: openai.OpenAI | None = None


def _get_client() -> openai.OpenAI:
    """Lazy-initialise and return the OpenAI-compatible client pointing to Ollama."""
    global _client
    if _client is None:
        _client = openai.OpenAI(
            base_url=OLLAMA_BASE_URL,
            api_key="ollama",  # Ollama doesn't need a real key
        )
    return _client


# ── token helpers ────────────────────────────────────────────────────

def _count_tokens(text: str, model: str = MODEL) -> int:
    """Return the approximate token count for *text*."""
    try:
        enc = tiktoken.encoding_for_model(model)
    except KeyError:
        enc = tiktoken.get_encoding("cl100k_base")
    return len(enc.encode(text))


def _split_at_function_boundaries(source: str) -> list[str]:
    """
    Split *source* into chunks of ≤ MAX_CHUNK_TOKENS, splitting only at
    top-level function / class boundaries so context is preserved.

    Falls back to a naive line-based split if the AST cannot be parsed.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Can't parse → return the whole thing (the LLM can still try)
        return [source]

    lines = source.splitlines(keepends=True)

    # Collect top-level node line ranges
    boundaries: list[tuple[int, int]] = []
    for node in ast.iter_child_nodes(tree):
        if hasattr(node, "lineno") and hasattr(node, "end_lineno"):
            boundaries.append((node.lineno, node.end_lineno or node.lineno))

    if not boundaries:
        return [source]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_tokens = 0

    for start, end in boundaries:
        segment = lines[start - 1 : end]
        segment_text = "".join(segment)
        seg_tokens = _count_tokens(segment_text)

        if current_tokens + seg_tokens > MAX_CHUNK_TOKENS and current_lines:
            chunks.append("".join(current_lines))
            current_lines = []
            current_tokens = 0

        current_lines.extend(segment)
        current_tokens += seg_tokens

    if current_lines:
        chunks.append("".join(current_lines))

    return chunks if chunks else [source]


# ── prompt templates ─────────────────────────────────────────────────

STAGE1_SYSTEM = (
    "You are a senior Python engineer doing a code review. "
    "Think step by step. Analyze only issues found in the static "
    "analysis — do not invent new ones. For each issue explain: "
    "what is wrong, why it is dangerous, and how to fix it."
)

STAGE2_SYSTEM = (
    "Return findings as a JSON array only, no extra text:\n"
    '[{"line_number": <int>, "severity": "Critical"|"Warning"|"Info", '
    '"issue": "<title>", "explanation": "<why>", '
    '"fix_suggestion": "<code or description>"}]\n'
    "Rank from most critical to least critical."
)


def _build_stage1_user(code: str, findings: dict[str, Any]) -> str:
    """Compose the Stage-1 user prompt."""
    return (
        "## Source Code\n```python\n"
        + code
        + "\n```\n\n## Static Analysis Findings\n```json\n"
        + json.dumps(findings, indent=2)
        + "\n```"
    )


# ── Ollama call with retry ──────────────────────────────────────────

@retry(
    retry=retry_if_exception_type(
        (openai.APITimeoutError, openai.APIConnectionError)
    ),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    stop=stop_after_attempt(3),
    reraise=True,
)
def _chat(system: str, user: str) -> str:
    """Send a chat-completion request to Ollama and return the assistant content."""
    client = _get_client()
    response = client.chat.completions.create(
        model=MODEL,
        temperature=0.2,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    content = response.choices[0].message.content
    if content is None:
        raise ValueError("Empty response from Ollama.")
    return content.strip()


# ── JSON extraction helper ───────────────────────────────────────────

def _extract_json_array(text: str) -> list[dict[str, Any]]:
    """
    Robustly extract a JSON array from *text*, which might contain
    markdown fences or leading prose.
    """
    # Try the whole string first
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass

    # Try to find a fenced code block
    match = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1).strip())
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass

    # Last resort: find outermost [ … ]
    bracket_match = re.search(r"\[.*\]", text, re.DOTALL)
    if bracket_match:
        try:
            data = json.loads(bracket_match.group(0))
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass

    logger.warning("Could not extract JSON array from LLM response.")
    return []


# ── public API ───────────────────────────────────────────────────────

def review_code(
    raw_code: str,
    ast_findings: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Run the two-stage Ollama review pipeline.

    Parameters
    ----------
    raw_code : str
        The original Python source code.
    ast_findings : dict
        The structured findings dict produced by ``ast_analyzer.analyse_code``.

    Returns
    -------
    list[dict]
        A severity-ranked list of review comments, each containing
        ``line_number``, ``severity``, ``issue``, ``explanation``, and
        ``fix_suggestion``.
    """
    token_count = _count_tokens(raw_code)
    logger.info("Source is ~%d tokens (limit %d).", token_count, MAX_CHUNK_TOKENS)

    # Split if necessary
    if token_count > MAX_CHUNK_TOKENS:
        chunks = _split_at_function_boundaries(raw_code)
        logger.info("Split source into %d chunk(s).", len(chunks))
    else:
        chunks = [raw_code]

    all_comments: list[dict[str, Any]] = []

    for idx, chunk in enumerate(chunks, 1):
        logger.info("Processing chunk %d/%d …", idx, len(chunks))

        # ── Stage 1: Chain-of-Thought reasoning ─────────────────────
        user_prompt = _build_stage1_user(chunk, ast_findings)
        reasoning = _chat(STAGE1_SYSTEM, user_prompt)
        logger.debug("Stage-1 reasoning (chunk %d): %s", idx, reasoning[:200])

        # ── Stage 2: Structured JSON output ─────────────────────────
        stage2_user = (
            "Based on your analysis below, produce the structured JSON array.\n\n"
            + reasoning
        )
        structured_text = _chat(STAGE2_SYSTEM, stage2_user)
        comments = _extract_json_array(structured_text)
        logger.info("Chunk %d yielded %d comment(s).", idx, len(comments))
        all_comments.extend(comments)

    # Rank: Critical → Warning → Info
    severity_order = {"Critical": 0, "Warning": 1, "Info": 2}
    all_comments.sort(key=lambda c: severity_order.get(c.get("severity", "Info"), 3))

    return all_comments


# ── CLI test block ───────────────────────────────────────────────────

if __name__ == "__main__":
    import textwrap
    from ast_analyzer import analyse_code  # sibling import

    logging.basicConfig(level=logging.INFO)

    sample = textwrap.dedent("""\
        def add_numbers(a, b, result=[]):
            result.append(a + b)
            if len(result) > 5:
                return result

        def fetch_data(url):
            try:
                data = open(url).read()
            except:
                data = None
            unused_var = 42
            return data
    """)

    findings = analyse_code(sample)
    print("── AST Findings ──")
    print(json.dumps(findings, indent=2))

    print("\n── LLM Review ──")
    comments = review_code(sample, findings)
    print(json.dumps(comments, indent=2))
