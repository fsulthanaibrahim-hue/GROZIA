# spike4_claude_streaming.py
"""Phase 0 spike: a REAL streamed Claude response, server-side only.

Proves three things before the AI assistant is built:
  1. The API key in services/api/.env works and the model is reachable.
  2. Tokens arrive incrementally (timestamps show the gaps).
  3. The same stream can be served as Server-Sent Events by FastAPI.

The key is read on the server only; nothing is sent to the browser except text.

Usage (from the repo root):
  python spikes/spike4_claude_streaming.py cli "Say hello to a supermarket owner in one sentence."
  python spikes/spike4_claude_streaming.py serve        # then: curl -N "http://127.0.0.1:8010/stream?q=hello"
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / "services" / "api" / ".env")

MODEL = "claude-opus-5-5"
SYSTEM = "You are GROZIA AI, a concise assistant for a neighbourhood supermarket. You have no access to shop data yet."


def client() -> anthropic.AsyncAnthropic:
    if not os.getenv("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set in services/api/.env")
    return anthropic.AsyncAnthropic(timeout=60.0, max_retries=2)


async def stream_text(question: str):
    """Yield ("text", chunk) items, then ("done", summary)."""
    async with client().beta.messages.stream(
        model=MODEL,
        max_tokens=2000,
        system=SYSTEM,
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # a safety-classifier decline is retried on another model instead of failing
        messages=[{"role": "user", "content": question}],
    ) as stream:
        async for text in stream.text_stream:
            yield "text", text
        final = await stream.get_final_message()
    yield "done", {
        "model": final.model,
        "stop_reason": final.stop_reason,
        "input_tokens": final.usage.input_tokens,
        "output_tokens": final.usage.output_tokens,
    }


def describe_error(exc: Exception) -> str:
    # Most specific first, as the SDK error hierarchy is nested.
    if isinstance(exc, anthropic.AuthenticationError):
        return "Invalid API key"
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "This key cannot use the model"
    if isinstance(exc, anthropic.NotFoundError):
        return f"Model {MODEL} not found for this key"
    if isinstance(exc, anthropic.RateLimitError):
        return "Rate limited - try again shortly"
    if isinstance(exc, anthropic.APIStatusError):
        return f"API error {exc.status_code}"
    if isinstance(exc, anthropic.APITimeoutError):
        return "Timed out"
    if isinstance(exc, anthropic.APIConnectionError):
        return "Cannot reach the Anthropic API"
    return f"Unexpected error: {exc.__class__.__name__}"


async def run_cli(question: str):
    start = time.perf_counter()
    first = None
    chunks = 0
    try:
        async for kind, value in stream_text(question):
            now = time.perf_counter() - start
            if kind == "text":
                first = first or now
                chunks += 1
                print(f"[{now:6.2f}s] {value!r}")
            else:
                print(f"\nfirst token after {first or 0:.2f}s, {chunks} chunks, total {now:.2f}s")
                print(json.dumps(value, indent=2))
    except anthropic.APIError as exc:
        print("FAILED:", describe_error(exc))
        sys.exit(1)


def serve():
    import uvicorn
    from fastapi import FastAPI
    from fastapi.responses import StreamingResponse

    app = FastAPI()

    @app.get("/stream")
    async def stream(q: str = "Say hello in one sentence."):
        async def events():
            try:
                async for kind, value in stream_text(q):
                    payload = {"text": value} if kind == "text" else value
                    yield f"event: {kind}\ndata: {json.dumps(payload)}\n\n"
            except anthropic.APIError as exc:
                yield f"event: error\ndata: {json.dumps({'message': describe_error(exc)})}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    uvicorn.run(app, host="127.0.0.1", port=8010)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "cli"
    if mode == "serve":
        serve()
    else:
        asyncio.run(run_cli(" ".join(sys.argv[2:]) or "Say hello to a supermarket owner in one sentence."))
