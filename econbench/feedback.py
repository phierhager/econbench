"""Accept website bug reports and hand them to the host's mail queue."""

from collections import deque
from email.message import EmailMessage
from email.policy import SMTP
from getpass import getuser
from html import escape
import os
from pathlib import Path
from socket import getfqdn
import subprocess
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool


PATH = "/feedback"
MAX_MESSAGE = 4000
MAX_BODY = 48 * 1024
SENDMAIL = "/usr/sbin/sendmail"
TEMPLATE = Path(__file__).parent / "static" / "feedback.html"
router = APIRouter(include_in_schema=False)
_submissions = deque()
_submission_lock = Lock()


def _page(message="", notice="", status=200):
    template = TEMPLATE.read_text(encoding="utf-8")
    content = template.replace("{{notice}}", f'<p role="status">{escape(notice)}</p>' if notice else "")
    return HTMLResponse(
        content.replace("{{message}}", escape(message)),
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def _recipient():
    recipient = os.getenv("ECONBENCH_FEEDBACK_RECIPIENT")
    if not recipient:
        raise HTTPException(404, "Feedback form unavailable")
    return recipient


def _reserve_submission():
    with _submission_lock:
        now = monotonic()
        while _submissions and now - _submissions[0] >= 600:
            _submissions.popleft()
        if len(_submissions) >= 10:
            return False
        _submissions.append(now)
        return True


def _send_report(recipient, message):
    email = EmailMessage(policy=SMTP)
    email["From"] = f"EconBench <{getuser()}@{getfqdn()}>"
    email["To"] = recipient
    email["Subject"] = "EconBench bug report"
    email.set_content(message)
    subprocess.run(
        [SENDMAIL, "-oi", "-t"],
        input=email.as_bytes(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=10,
    )


@router.api_route(PATH, methods=["GET", "HEAD"])
def feedback_form(sent: bool = False):
    _recipient()
    return _page(notice="Your bug report was submitted." if sent else "")


@router.post(PATH)
async def submit_feedback(request: Request):
    recipient = _recipient()
    try:
        origin = urlsplit(request.headers.get("origin", ""))
    except ValueError:
        raise HTTPException(403, "Submit the form from the EconBench website") from None
    if origin.scheme not in {"https", "http"} or origin.netloc != request.headers.get("host"):
        raise HTTPException(403, "Submit the form from the EconBench website")
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Submit the website feedback form")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "Bug report is too large")
    try:
        fields = parse_qs(body.decode("ascii"), encoding="utf-8", errors="strict", max_num_fields=4)
    except ValueError:
        raise HTTPException(400, "Invalid form submission") from None
    messages = fields.get("message", [""])
    message = messages[0].strip() if len(messages) == 1 else ""
    if not 10 <= len(message) <= MAX_MESSAGE or "\x00" in message:
        return _page(message[:MAX_MESSAGE], "Enter a bug report of 10 to 4,000 characters.", 422)
    if not _reserve_submission():
        return _page(message, "Too many reports were submitted. Try again in a few minutes.", 429)
    try:
        await run_in_threadpool(_send_report, recipient, message)
    except (OSError, subprocess.SubprocessError):
        return _page(message, "Your report could not be sent. Please try again later.", 503)
    return RedirectResponse(f"{PATH}?sent=true", status_code=303)
