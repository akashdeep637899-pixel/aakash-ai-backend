#!/usr/bin/env python3
"""Tiny local web app for the chatbot."""

from __future__ import annotations

import json
import os
import random
import re
import smtplib
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from chatbot import ask_openai, load_dotenv


ROOT = Path(__file__).parent
WEB_DIR = ROOT / "web"
HISTORY: list[tuple[str, str]] = []
OTP_TTL_SECONDS = 300
OTP_STORE: dict[str, dict[str, int | str]] = {}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


class ChatHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def do_GET(self) -> None:
        if urlparse(self.path).path == "/api/status":
            self.send_json(
                {
                    "ready": True,
                    "hasKey": bool(load_key_preview()),
                    "historyCount": len(HISTORY) // 2,
                }
            )
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/reset":
            HISTORY.clear()
            self.send_json({"ok": True})
            return

        if path == "/api/auth/request-otp":
            self.handle_request_otp()
            return

        if path == "/api/auth/verify-otp":
            self.handle_verify_otp()
            return

        if path != "/api/chat":
            self.send_error(404, "Not found")
            return

        try:
            body_size = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(body_size).decode("utf-8")
            payload = json.loads(body)
            message = str(payload.get("message", "")).strip()
            mode = str(payload.get("mode", "general")).strip() or "general"
            if not message:
                self.send_json({"error": "Message is empty."}, status=400)
                return

            answer = ask_openai(message, HISTORY, mode)
            HISTORY.append(("User", message))
            HISTORY.append(("Assistant", answer))
            self.send_json({"answer": answer, "historyCount": len(HISTORY) // 2})
        except RuntimeError as exc:
            self.send_json({"error": str(exc)}, status=500)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json({"error": "Invalid request."}, status=400)

    def read_json(self) -> dict:
        body_size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(body_size).decode("utf-8")
        return json.loads(body)

    def handle_request_otp(self) -> None:
        try:
            payload = self.read_json()
            channel = str(payload.get("channel", "")).strip().lower()
            target = str(payload.get("target", "")).strip()
            normalized = normalize_auth_target(channel, target)
            otp = f"{random.SystemRandom().randint(0, 999999):06d}"
            send_otp(channel, normalized, otp)
            OTP_STORE[normalized] = {
                "otp": otp,
                "expires": int(time.time()) + OTP_TTL_SECONDS,
                "attempts": 0,
            }
            self.send_json({"ok": True, "expiresIn": OTP_TTL_SECONDS})
        except ValueError as exc:
            self.send_json({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            self.send_json({"error": str(exc)}, status=503)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json({"error": "Invalid request."}, status=400)

    def handle_verify_otp(self) -> None:
        try:
            payload = self.read_json()
            channel = str(payload.get("channel", "")).strip().lower()
            target = str(payload.get("target", "")).strip()
            otp = str(payload.get("otp", "")).strip()
            normalized = normalize_auth_target(channel, target)
            if not re.fullmatch(r"\d{6}", otp):
                self.send_json({"error": "Enter a valid 6-digit OTP."}, status=400)
                return

            record = OTP_STORE.get(normalized)
            if not record:
                self.send_json({"error": "OTP was not requested or has expired."}, status=401)
                return
            if int(record["expires"]) < int(time.time()):
                OTP_STORE.pop(normalized, None)
                self.send_json({"error": "OTP expired. Request a new OTP."}, status=401)
                return
            if int(record["attempts"]) >= 5:
                OTP_STORE.pop(normalized, None)
                self.send_json({"error": "Too many attempts. Request a new OTP."}, status=429)
                return
            if str(record["otp"]) != otp:
                record["attempts"] = int(record["attempts"]) + 1
                self.send_json({"error": "Incorrect OTP."}, status=401)
                return

            OTP_STORE.pop(normalized, None)
            self.send_json({"ok": True, "user": {"channel": channel, "target": normalized}})
        except ValueError as exc:
            self.send_json({"error": str(exc)}, status=400)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json({"error": "Invalid request."}, status=400)

    def send_json(self, payload: dict, status: int = 200) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def load_key_preview() -> str:
    key = ""
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("OPENAI_API_KEY="):
                key = line.split("=", 1)[1].strip()
                break
    return key


def normalize_auth_target(channel: str, target: str) -> str:
    if channel == "email":
        normalized = target.lower()
        if not EMAIL_RE.fullmatch(normalized):
            raise ValueError("Enter a valid email address.")
        return normalized
    if channel == "phone":
        normalized = re.sub(r"[\s()-]", "", target)
        if not PHONE_RE.fullmatch(normalized):
            raise ValueError("Enter a valid phone number with country code, for example +919876543210.")
        return normalized
    raise ValueError("Choose email or phone login.")


def send_otp(channel: str, target: str, otp: str) -> None:
    if channel == "email":
        send_email_otp(target, otp)
        return
    if channel == "phone":
        send_sms_otp(target, otp)
        return
    raise ValueError("Choose email or phone login.")


def send_email_otp(target: str, otp: str) -> None:
    host = os.environ.get("SMTP_HOST", "")
    username = os.environ.get("SMTP_USERNAME", "")
    password = os.environ.get("SMTP_PASSWORD", "")
    sender = os.environ.get("SMTP_FROM", username)
    port = int(os.environ.get("SMTP_PORT", "587"))
    if not host or not username or not password or not sender:
        raise RuntimeError(
            "Email OTP is not configured. Set Gmail SMTP values in .env: "
            "SMTP_HOST=smtp.gmail.com, SMTP_PORT=587, SMTP_USERNAME, SMTP_PASSWORD, and SMTP_FROM."
        )

    message = EmailMessage()
    message["Subject"] = "Aakash AI login OTP"
    message["From"] = sender
    message["To"] = target
    message.set_content(f"Your Aakash AI OTP is {otp}. It expires in 5 minutes.")

    with smtplib.SMTP(host, port, timeout=20) as smtp:
        smtp.starttls()
        smtp.login(username, password)
        smtp.send_message(message)


def send_sms_otp(target: str, otp: str) -> None:
    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    from_number = os.environ.get("TWILIO_FROM_NUMBER", "")
    if not account_sid or not auth_token or not from_number:
        raise RuntimeError("SMS OTP is not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_FROM_NUMBER.")

    body = urllib.parse.urlencode(
        {
            "To": target,
            "From": from_number,
            "Body": f"Your Aakash AI OTP is {otp}. It expires in 5 minutes.",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json",
        data=body,
        method="POST",
    )
    credentials = f"{account_sid}:{auth_token}".encode("utf-8")
    import base64

    request.add_header("Authorization", f"Basic {base64.b64encode(credentials).decode('ascii')}")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(request, timeout=20) as response:
        if response.status >= 300:
            raise RuntimeError("SMS OTP delivery failed.")


def main() -> int:
    load_dotenv()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer((host, port), ChatHandler)
    print(f"AI web app ready: http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
