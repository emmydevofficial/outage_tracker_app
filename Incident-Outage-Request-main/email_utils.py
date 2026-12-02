"""Transactional email via Resend for the Protection Guarantee workflow.

Every email this app sends is also BCC'd to ADMIN_NOTIFY_EMAIL, so there is
always one inbox with a full audit trail of every notification sent --
no per-call opt-in needed, it's baked into send_email() itself.

Sending is always best-effort: a Resend outage or bad address must never
block an approve/reject/submit action, so failures are swallowed and
logged to stdout (visible in the Streamlit process log) rather than raised.

Branding: the TCN logo is embedded inline via Resend's CID-attachment
support (not a hosted URL) so the email still renders the logo even if the
app server is down or unreachable -- referenced in HTML as cid:tcn_logo,
matching the attachments entry's content_id below.
"""
import base64
import os
from pathlib import Path

import requests

RESEND_API_KEY = os.getenv("RESEND_API_KEY")
FROM_EMAIL = os.getenv("RESEND_FROM_EMAIL", "TCN Protection Guarantee <notifications@mail.emmyautomate.com>")
ADMIN_NOTIFY_EMAIL = os.getenv("ADMIN_NOTIFY_EMAIL")

LOGO_PATH = Path(__file__).parent / "assets" / "tcn_logo.png"
LOGO_CONTENT_ID = "tcn_logo"

TCN_BLUE = "#1e3a7a"
TCN_RED = "#c81e28"
TCN_TEAL = "#1F6C9F"
TCN_GREEN = "#346538"
TCN_AMBER = "#956400"


def _logo_b64() -> str | None:
    try:
        return base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    except Exception:
        return None


def _wrap_branded_html(body_html: str, badge_color: str, badge_text: str) -> str:
    """Wraps a notification's inner HTML in the shared TCN-branded template:
    a dark-blue header with the logo, a colored status badge, the message
    body, and a plain-text footer. Table-based layout (not flexbox/divs for
    the header) since Outlook's rendering engine ignores modern CSS."""
    return f"""\
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="max-width:560px;margin:0 auto;border:1px solid #e5e5e5;border-radius:8px;overflow:hidden;font-family:Arial,Helvetica,sans-serif;background:#ffffff;">
  <tr>
    <td style="background:{TCN_BLUE};padding:20px 24px;">
      <table cellpadding="0" cellspacing="0" border="0">
        <tr>
          <td style="padding-right:12px;vertical-align:middle;">
            <img src="cid:{LOGO_CONTENT_ID}" width="40" height="40" alt="TCN"
                 style="display:block;border-radius:8px;background:#ffffff;padding:4px;">
          </td>
          <td style="vertical-align:middle;">
            <div style="color:#ffffff;font-size:16px;font-weight:bold;">Transmission Company of Nigeria</div>
            <div style="color:#c9d4ec;font-size:12px;letter-spacing:0.04em;text-transform:uppercase;">Protection Guarantee (OF.1)</div>
          </td>
        </tr>
      </table>
    </td>
  </tr>
  <tr>
    <td style="padding:24px 24px 8px 24px;">
      <span style="display:inline-block;background:{badge_color};color:#ffffff;font-size:11px;font-weight:bold;
                   letter-spacing:0.04em;text-transform:uppercase;padding:5px 12px;border-radius:999px;">
        {badge_text}
      </span>
    </td>
  </tr>
  <tr>
    <td style="padding:8px 24px 24px 24px;color:#37352F;font-size:15px;line-height:1.6;">
      {body_html}
    </td>
  </tr>
  <tr>
    <td style="background:#FAFAFA;padding:16px 24px;font-size:12px;color:#8A8580;border-top:1px solid #e5e5e5;">
      Automated notification from the TCN Incident &amp; Outage Request System. Please do not reply to this email.
    </td>
  </tr>
</table>
"""


def _post_to_resend(to: str, subject: str, html: str, cc: list[str] | None = None,
                     bcc: list[str] | None = None) -> bool:
    payload = {"from": FROM_EMAIL, "to": [to], "subject": subject, "html": html}
    if cc:
        payload["cc"] = cc
    if bcc:
        payload["bcc"] = bcc

    logo_b64 = _logo_b64()
    if logo_b64:
        payload["attachments"] = [{
            "content": logo_b64,
            "filename": "tcn_logo.png",
            "content_type": "image/png",
            "content_id": LOGO_CONTENT_ID,
        }]

    try:
        r = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
            json=payload,
            timeout=10,
        )
        if r.status_code != 200:
            print(f"[email_utils] Resend send to {to!r} failed ({r.status_code}): {r.text}")
        return r.status_code == 200
    except Exception as exc:
        print(f"[email_utils] Resend send to {to!r} raised: {exc}")
        return False


def send_email(to: str | None, subject: str, html: str, cc: list[str] | None = None) -> bool:
    """Returns True if Resend accepted the email to the primary recipient,
    False otherwise (missing API key, missing recipient, or a request
    error) -- callers should treat False as "couldn't notify" and carry
    on, not as a reason to fail.

    cc: up to 2 additional requester-entered addresses (the primary `to`
    is always the first email entered on the form or at link-creation).

    The admin BCC rides along on the primary send when possible, but a bad
    or missing recipient address (e.g. a placeholder like name@example.com,
    which Resend's API rejects outright) must never cause the admin's own
    monitoring copy to silently vanish too -- so if the primary send fails
    or there's no recipient at all, the admin still gets a standalone copy,
    tagged in the subject so it's clear the intended recipient didn't."""
    if not RESEND_API_KEY:
        return False

    admin_bcc = [ADMIN_NOTIFY_EMAIL] if ADMIN_NOTIFY_EMAIL and ADMIN_NOTIFY_EMAIL != to else []

    sent_to_primary = False
    if to:
        sent_to_primary = _post_to_resend(to, subject, html, cc=cc, bcc=admin_bcc or None)

    if not sent_to_primary and admin_bcc:
        reason = "no email on file for recipient" if not to else "primary recipient send failed"
        _post_to_resend(ADMIN_NOTIFY_EMAIL, f"[{reason}] {subject}", html)

    return sent_to_primary


APP_LOGIN_URL = os.getenv("INCIDENT_APP_BASE_URL", "http://93.127.137.148:8503")


def notify_niso_assigned(to: str | None, file_number: str, station_name: str, region: str) -> bool:
    """Sent to a specific NISO staff member's email when a TCN operator
    forwards a request for final approval -- a heads-up to log in and
    look, not an access grant (any NISO operator covering the region can
    already act on it from their own queue regardless)."""
    body = (
        f"<p>A Protection Guarantee request for <b>{station_name}</b> ({region} region, "
        f"file no. <b>{file_number}</b>) has been reviewed by the TCN operator and is now "
        f"waiting for your final approval.</p>"
        f"<p><a href=\"{APP_LOGIN_URL}\" style=\"display:inline-block;background:{TCN_TEAL};color:#ffffff;"
        f"text-decoration:none;padding:10px 18px;border-radius:6px;font-weight:bold;\">Log in to review</a></p>"
    )
    return send_email(to, f"Protection Guarantee awaiting your approval -- {file_number}",
                       _wrap_branded_html(body, TCN_TEAL, "Awaiting Your Approval"))


def notify_pg_link_created(to: str | None, link_url: str, region: str, expires_at) -> bool:
    body = (
        f"<p>You've been asked to fill out a Protection Guarantee (OF.1) request for the "
        f"<b>{region}</b> region.</p>"
        f"<p><a href=\"{link_url}\" style=\"display:inline-block;background:{TCN_BLUE};color:#ffffff;"
        f"text-decoration:none;padding:10px 18px;border-radius:6px;font-weight:bold;\">Open the form</a></p>"
        f"<p style=\"font-size:13px;color:#8A8580;\">Or copy this link: {link_url}</p>"
        f"<p>This link is valid until <b>{expires_at:%Y-%m-%d %H:%M}</b>.</p>"
    )
    return send_email(to, "Protection Guarantee (OF.1) -- please fill this form",
                       _wrap_branded_html(body, TCN_BLUE, "Action Needed"))


def notify_pg_submitted(to: str | None, file_number: str, station_name: str, cc: list[str] | None = None) -> bool:
    body = (
        f"<p>Your Protection Guarantee request for <b>{station_name}</b> "
        f"(file no. <b>{file_number}</b>) has been submitted and is now with "
        f"the TCN operator for review.</p>"
    )
    return send_email(to, f"Protection Guarantee submitted -- {file_number}",
               _wrap_branded_html(body, TCN_BLUE, "Submitted"), cc=cc)


def notify_pg_forwarded_to_niso(to: str | None, file_number: str, station_name: str,
                                 cc: list[str] | None = None, niso_email: str | None = None) -> bool:
    assigned_note = f" (now with <b>{niso_email}</b> for approval)" if niso_email else ""
    body = (
        f"<p>Your Protection Guarantee request for <b>{station_name}</b> "
        f"(file no. <b>{file_number}</b>) has been reviewed by the TCN operator "
        f"and forwarded to NISO for final approval{assigned_note}.</p>"
    )
    return send_email(to, f"Protection Guarantee reviewed -- {file_number}",
               _wrap_branded_html(body, TCN_TEAL, "Under NISO Review"), cc=cc)


def notify_pg_approved(to: str | None, file_number: str, station_name: str, cc: list[str] | None = None) -> bool:
    body = (
        f"<p>Your Protection Guarantee request for <b>{station_name}</b> "
        f"(file no. <b>{file_number}</b>) has been <b>approved</b> by NISO.</p>"
    )
    return send_email(to, f"Protection Guarantee APPROVED -- {file_number}",
               _wrap_branded_html(body, TCN_GREEN, "Approved"), cc=cc)


def notify_pg_sent_back_to_technical(to: str | None, file_number: str, station_name: str, note: str,
                                      cc: list[str] | None = None) -> bool:
    body = (
        f"<p>Your Protection Guarantee request for <b>{station_name}</b> "
        f"(file no. <b>{file_number}</b>) was sent back by the TCN operator for "
        f"correction. Reason given:</p><blockquote style=\"margin:0;padding:10px 14px;background:#FBEAEA;"
        f"border-left:3px solid {TCN_RED};border-radius:4px;\">{note}</blockquote>"
        f"<p>Please use your original link to update and resubmit it.</p>"
    )
    return send_email(to, f"Protection Guarantee needs correction -- {file_number}",
               _wrap_branded_html(body, TCN_RED, "Needs Correction"), cc=cc)


def notify_pg_sent_back_to_tcn(to: str | None, file_number: str, station_name: str, note: str,
                                cc: list[str] | None = None) -> bool:
    body = (
        f"<p>NISO sent your Protection Guarantee request for <b>{station_name}</b> "
        f"(file no. <b>{file_number}</b>) back to the TCN operator for further review. "
        f"Reason given:</p><blockquote style=\"margin:0;padding:10px 14px;background:#FBF3E3;"
        f"border-left:3px solid {TCN_AMBER};border-radius:4px;\">{note}</blockquote>"
    )
    return send_email(to, f"Protection Guarantee sent back to TCN -- {file_number}",
               _wrap_branded_html(body, TCN_AMBER, "Sent Back To TCN"), cc=cc)
