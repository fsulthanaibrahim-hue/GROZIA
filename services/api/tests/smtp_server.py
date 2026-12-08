"""A small real SMTP server for tests (no extra packages): it speaks the SMTP protocol over TCP to smtplib, checks the
login, can refuse chosen recipients, and keeps every message it accepted. Used by test_return_emails.py, and can run on
its own for a manual check of the app:  python tests/smtp_server.py 2525 [folder to save .eml files]
"""
import base64
import socketserver
import sys
import threading
from email import message_from_bytes, policy
from pathlib import Path


class SmtpServer:
    def __init__(self, username: str = "", password: str = "", refuse: tuple[str, ...] = (), save_dir: str | None = None):
        self.username, self.password, self.refuse = username, password, set(refuse)
        self.messages: list = []       # email.message.EmailMessage, in the order accepted
        self.envelopes: list[tuple[str, list[str]]] = []
        self.logins: list[str] = []
        self.save_dir = Path(save_dir) if save_dir else None
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def reply(self, line: str):
                self.wfile.write((line + "\r\n").encode())

            def line(self) -> str | None:
                raw = self.rfile.readline(65536)
                return raw.decode("utf-8", "replace").rstrip("\r\n") if raw else None

            def handle(self):
                self.reply("220 grozia-test-smtp ready")
                authed = not outer.username
                sender, rcpts = None, []
                while True:
                    cmd = self.line()
                    if cmd is None:
                        return
                    verb = cmd.split(" ", 1)[0].upper()
                    arg = cmd[len(verb):].strip()
                    if verb in ("EHLO", "HELO"):
                        self.reply("250-grozia-test-smtp")
                        self.reply("250-AUTH PLAIN LOGIN")
                        self.reply("250 8BITMIME")
                    elif verb == "AUTH":
                        mech, _, initial = arg.partition(" ")
                        if mech.upper() == "PLAIN":
                            if not initial:
                                self.reply("334 ")
                                initial = self.line() or ""
                            parts = base64.b64decode(initial).split(b"\0")
                            user, pw = parts[-2].decode(), parts[-1].decode()
                        else:  # LOGIN
                            self.reply("334 VXNlcm5hbWU6")
                            user = base64.b64decode(self.line() or "").decode()
                            self.reply("334 UGFzc3dvcmQ6")
                            pw = base64.b64decode(self.line() or "").decode()
                        if user == outer.username and pw == outer.password:
                            authed = True
                            outer.logins.append(user)
                            self.reply("235 2.7.0 Authentication successful")
                        else:
                            self.reply("535 5.7.8 Username and Password not accepted")
                    elif verb == "MAIL":
                        if not authed:
                            self.reply("530 5.7.0 Authentication required")
                            continue
                        sender, rcpts = arg.split(":", 1)[1].strip().split(" ")[0].strip("<>"), []
                        self.reply("250 2.1.0 OK")
                    elif verb == "RCPT":
                        to = arg.split(":", 1)[1].strip().strip("<>")
                        if to in outer.refuse:
                            self.reply(f"550 5.1.1 <{to}>: Recipient address rejected: User unknown")
                        else:
                            rcpts.append(to)
                            self.reply("250 2.1.5 OK")
                    elif verb == "DATA":
                        if not rcpts:
                            self.reply("554 5.5.1 No valid recipients")
                            continue
                        self.reply("354 End data with <CR><LF>.<CR><LF>")
                        chunks = []
                        while True:
                            raw = self.rfile.readline(1 << 20)
                            if not raw or raw in (b".\r\n", b".\n"):
                                break
                            chunks.append(raw[1:] if raw.startswith(b"..") else raw)
                        data = b"".join(chunks)
                        msg = message_from_bytes(data, policy=policy.default)
                        outer.messages.append(msg)
                        outer.envelopes.append((sender, list(rcpts)))
                        if outer.save_dir:
                            outer.save_dir.mkdir(parents=True, exist_ok=True)
                            (outer.save_dir / f"{len(outer.messages):03d}.eml").write_bytes(data)
                        self.reply("250 2.0.0 OK queued")
                    elif verb in ("RSET", "NOOP"):
                        self.reply("250 OK")
                    elif verb == "QUIT":
                        self.reply("221 2.0.0 Bye")
                        return
                    else:
                        self.reply("502 5.5.2 Command not recognised")

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def bind(self, port: int):
        """Re-create the listening socket on a fixed port (for the standalone mode)."""
        self.server.server_close()
        self.server = type(self.server)(("127.0.0.1", port), self.server.RequestHandlerClass)
        self.port = port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)


if __name__ == "__main__":
    s = SmtpServer(save_dir=sys.argv[2] if len(sys.argv) > 2 else None)
    s.bind(int(sys.argv[1]) if len(sys.argv) > 1 else 2525)
    print(f"test SMTP server on 127.0.0.1:{s.port}", flush=True)
    s.server.serve_forever()
