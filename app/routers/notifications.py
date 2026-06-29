from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import get_employees_db
from app.models.model import NotificationToken
from app.schemas.notifications import NotificationTokenRequest
from app.utils.authentication import get_current_user
from app.utils.response import SuccessResponse
from app.utils.utils import encrypt_token, generate_random_digit_id

router = APIRouter()


@router.post("/notification-token")
def upsert_notification_token(
    payload: NotificationTokenRequest,
    db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user

    employee_id = current_user.data["employee_id"]
    encrypted_token = encrypt_token(payload.token)
    token_obj = (
        db.query(NotificationToken)
        .filter(
            NotificationToken.employee_id == employee_id,
            NotificationToken.device_type == payload.device_type,
        )
        .first()
    )

    if token_obj:
        if token_obj.token == encrypted_token:
            return SuccessResponse(
                code=200, message="Notification token already exists"
            )
        else:
            token_obj.token = encrypted_token
            db.commit()
            return SuccessResponse(
                code=200, message="Notification token updated successfully"
            )
    else:
        new_token = NotificationToken(
            id=generate_random_digit_id(db),
            employee_id=employee_id,
            token=encrypted_token,
            device_type=payload.device_type,
        )
        db.add(new_token)
        db.commit()
        return SuccessResponse(
            code=200, message="Notification token added/updated successfully"
        )
