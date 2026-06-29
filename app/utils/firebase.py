# for sending push notifications using Firebase Cloud Messaging (FCM)
import os

import firebase_admin
from firebase_admin import credentials, messaging
from sqlalchemy.orm import Session

from app.models.model import NotificationToken
from app.utils.utils import decrypt_token

FIREBASE_CREDENTIALS_PATH = os.getenv("FIREBASE_CREDENTIALS_PATH")
if not FIREBASE_CREDENTIALS_PATH:
    raise RuntimeError(
        """FIREBASE_CREDENTIALS_PATH environment variable not set.
                       Please set it to the location of your firebase.json credentials file."""
    )

cred = credentials.Certificate(FIREBASE_CREDENTIALS_PATH)
firebase_admin.initialize_app(cred)


def send_push_notification(token, title, body, data=None):
    message = messaging.Message(
        notification=messaging.Notification(
            title=title,
            body=body,
        ),
        token=token,
        data=data or {},
    )
    response = messaging.send(message)
    return response


# function to send messages to the employees and this will be called everywhere where needed
def notify_employee(
    db: Session,
    employee_id: int,
    title: str,
    body: str,
    data: dict = None,
):
    token_objs = (
        db.query(NotificationToken)
        .filter(
            NotificationToken.employee_id == employee_id,
        )
        .all()
    )
    if not token_objs:
        return

    data = {k: str(v) for k, v in data.items()}

    for token_obj in token_objs:
        firebase_token = decrypt_token(token_obj.token)
        # print("Decreypted Token:", firebase_token)  # Debugging line
        if not firebase_token:
            # print(f"Skipping notification: No FCM token for employee {employee_id}")
            continue
        try:
            send_push_notification(firebase_token, title, body, data)
        except Exception as e:
            print(f"Failed to send FCM notification to employee {employee_id}: {e}")
