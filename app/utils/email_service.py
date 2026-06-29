import base64
import logging
import os
from typing import List, Optional

import sib_api_v3_sdk
from sib_api_v3_sdk.rest import ApiException

logger = logging.getLogger(__name__)

BREVO_API_KEY = os.getenv("BREVO_API_KEY")
EMAIL_FROM_NAME = os.getenv("EMAIL_FROM_NAME")
EMAIL_FROM_ADDRESS = os.getenv("EMAIL_FROM_ADDRESS")


def send_email(
    to_email: str,
    to_name: str,
    subject: str,
    html_content: str,
    text_content: str = None,
    attachments: Optional[List[dict]] = None,
) -> bool:
    """
    Send a transactional email via Brevo.

    attachments: optional list of {"name": "report.xlsx", "content": <bytes>}.
    Bytes are base64-encoded for Brevo (which is what the SDK expects).
    """
    configuration = sib_api_v3_sdk.Configuration()
    configuration.api_key["api-key"] = BREVO_API_KEY

    api_instance = sib_api_v3_sdk.TransactionalEmailsApi(
        sib_api_v3_sdk.ApiClient(configuration)
    )

    payload = dict(
        to=[{"email": to_email, "name": to_name}],
        sender={"email": EMAIL_FROM_ADDRESS, "name": EMAIL_FROM_NAME},
        subject=subject,
        html_content=html_content,
        text_content=text_content or html_content,
    )

    if attachments:
        encoded = []
        for att in attachments:
            raw = att.get("content")
            if raw is None:
                continue
            if isinstance(raw, str):
                # already base64
                b64 = raw
            else:
                b64 = base64.b64encode(raw).decode("ascii")
            encoded.append({"name": att["name"], "content": b64})
        if encoded:
            payload["attachment"] = encoded

    if not BREVO_API_KEY:
        logger.error("Brevo email send aborted: BREVO_API_KEY is not set")
        return False
    if not EMAIL_FROM_ADDRESS:
        logger.error("Brevo email send aborted: EMAIL_FROM_ADDRESS is not set")
        return False

    send_smtp_email = sib_api_v3_sdk.SendSmtpEmail(**payload)
    try:
        api_instance.send_transac_email(send_smtp_email)
        return True
    except ApiException as e:
        logger.error(
            "Brevo email send failed: status=%s reason=%s body=%s to=%s subject=%r sender=%s",
            getattr(e, "status", None),
            getattr(e, "reason", None),
            getattr(e, "body", None),
            to_email,
            subject,
            EMAIL_FROM_ADDRESS,
        )
        return False
    except Exception as e:
        logger.exception(
            "Brevo email send failed with unexpected error: to=%s subject=%r sender=%s err=%s",
            to_email,
            subject,
            EMAIL_FROM_ADDRESS,
            e,
        )
        return False
