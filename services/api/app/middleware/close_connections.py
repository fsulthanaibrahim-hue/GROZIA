"""Connection: close on every HTTP response (see the class docstring for why)."""


class CloseConnections:
    """Answer every HTTP request with `Connection: close`.

    The web app reaches this API through the Next.js /api proxy. In development (`next dev`) that proxy keeps idle
    connections open and reuses them, while uvicorn closes idle connections after 5 seconds (unless started with
    --timeout-keep-alive 75). When both happen at once the proxy's request lands on a closed socket and the user gets a
    500 that the API never produced. Not reusing connections removes that race however the server is started; on the
    local network a new connection per request costs well under a millisecond. Pure ASGI, so streamed (SSE) answers
    are passed through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_closing(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"connection"]
                message = {**message, "headers": [*headers, (b"connection", b"close")]}
            await send(message)

        await self.app(scope, receive, send_closing)
