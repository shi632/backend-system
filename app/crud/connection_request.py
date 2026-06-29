import logging

from sqlalchemy import Date, cast, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.model import ConnectionRequest
from app.schemas.connection_request import (
    ConnectionRequestCreate,
    ConnectionRequestResponse,
)
from app.utils.email_service import EMAIL_FROM_ADDRESS, send_email
from app.utils.response import ErrorResponse, SuccessResponse

logger = logging.getLogger(__name__)


def _build_connection_request_email_html(payload: ConnectionRequestCreate) -> str:
    """Render the HTML body for a new connection-request notification."""

    message_html = (payload.message or "—").replace("\n", "<br>")
    company_html = payload.company or "—"
    workforce_html = payload.workforce_size.value if payload.workforce_size else "—"
    if payload.country_code and payload.phone:
        phone_html = f"{payload.country_code} {payload.phone}"
    elif payload.phone:
        phone_html = payload.phone
    elif payload.country_code:
        phone_html = payload.country_code
    else:
        phone_html = "—"
    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: Arial, Helvetica, sans-serif; color: #333; background: #f5f5f5; margin: 0; padding: 0; }}
            .container {{ max-width: 600px; margin: 30px auto; background: #ffffff; border: 1px solid #ddd; }}
            .header {{ background: #2c3e50; color: #fff; padding: 20px 30px; border-bottom: 3px solid #3498db; }}
            .header h1 {{ margin: 0; font-size: 20px; font-weight: normal; }}
            .body {{ padding: 25px 30px; }}
            .row {{ margin-bottom: 16px; }}
            .label {{ font-size: 12px; font-weight: bold; color: #555; text-transform: uppercase; margin-bottom: 4px; }}
            .value {{ font-size: 14px; padding: 8px 10px; background: #fafafa; border: 1px solid #e5e5e5; border-radius: 3px; }}
            .message {{ white-space: pre-wrap; word-wrap: break-word; min-height: 50px; }}
            .footer {{ background: #f8f8f8; padding: 15px 30px; text-align: center; font-size: 12px; color: #777; border-top: 1px solid #ddd; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header"><h1>New Connection / Demo Request</h1></div>
            <div class="body">
                <div class="row"><div class="label">Full Name</div><div class="value">{payload.full_name}</div></div>
                <div class="row"><div class="label">Company</div><div class="value">{company_html}</div></div>
                <div class="row"><div class="label">Work Email</div><div class="value"><a href="mailto:{payload.work_email}">{payload.work_email}</a></div></div>
                <div class="row"><div class="label">Phone</div><div class="value">{phone_html}</div></div>
                <div class="row"><div class="label">Workforce Size</div><div class="value">{workforce_html}</div></div>
                <div class="row"><div class="label">What are you trying to fix?</div><div class="value message">{message_html}</div></div>
            </div>
            <div class="footer">This lead was submitted from the marketing site.</div>
        </div>
    </body>
    </html>
    """


def _notify_new_connection_request(payload: ConnectionRequestCreate) -> None:
    """Send a notification email about a new connection request.

    Failures are logged but never raised - email delivery must not block the
    user-facing submission flow.
    """

    if not EMAIL_FROM_ADDRESS:
        logger.warning(
            "EMAIL_FROM_ADDRESS is not configured; skipping connection-request notification."
        )
        return

    try:
        send_email(
            to_email=EMAIL_FROM_ADDRESS,
            to_name="Admin",
            subject=(
                f"New connection request from {payload.full_name}"
                + (f" ({payload.company})" if payload.company else "")
            ),
            html_content=_build_connection_request_email_html(payload),
        )
    except Exception:  # pragma: no cover - defensive: never break the request flow
        logger.exception("Failed to send connection-request notification email")


def create_connection_request(
    *, db: Session, payload: ConnectionRequestCreate
):
    """Persist a single marketing-site connection / demo-request submission."""

    try:
        record = ConnectionRequest(
            full_name=payload.full_name,
            company=payload.company,
            work_email=str(payload.work_email),
            country_code=payload.country_code,
            phone=payload.phone,
            workforce_size=(
                payload.workforce_size.value if payload.workforce_size else None
            ),
            message=payload.message,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        return ErrorResponse(
            code=500,
            message=f"Failed to save connection request: {exc}",
        )

    _notify_new_connection_request(payload)

    return SuccessResponse(
        code=201,
        message=(
            "Thanks for reaching out! Your request has been received and our "
            "team will get back to you shortly."
        ),
        data=ConnectionRequestResponse.model_validate(record).model_dump(),
    )


def get_connection_requests(*, db: Session, filters: dict):
    """Return a paginated, filtered list of connection requests."""

    search = filters.get("search")
    workforce_size = filters.get("workforce_size")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    page = filters.get("page") or 1
    page_size = filters.get("page_size") or 10
    is_all = filters.get("is_all", False)

    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
        )
    if from_date and to_date and from_date > to_date:
        return ErrorResponse(
            code=400,
            message="from_date cannot be greater than to_date.",
        )

    query = db.query(ConnectionRequest)

    if workforce_size is not None:
        # Accept both enum and raw string values.
        value = (
            workforce_size.value
            if hasattr(workforce_size, "value")
            else workforce_size
        )
        query = query.filter(ConnectionRequest.workforce_size == value)

    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                ConnectionRequest.full_name.ilike(pattern),
                ConnectionRequest.company.ilike(pattern),
                ConnectionRequest.work_email.ilike(pattern),
                ConnectionRequest.phone.ilike(pattern),
            )
        )

    if from_date and to_date:
        query = query.filter(
            cast(ConnectionRequest.created_at, Date) >= from_date,
            cast(ConnectionRequest.created_at, Date) <= to_date,
        )

    total_records = query.count()

    if is_all:
        records = query.order_by(ConnectionRequest.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(records)
    else:
        total_pages = (total_records + page_size - 1) // page_size if page_size else 0
        offset = (page - 1) * page_size
        records = (
            query.order_by(ConnectionRequest.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )

    return SuccessResponse(
        code=200,
        message="Connection requests fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "connection_requests": [
                ConnectionRequestResponse.model_validate(r).model_dump()
                for r in records
            ],
        },
    )
