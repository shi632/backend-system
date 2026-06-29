from fastapi import APIRouter

from app.schemas.landing_page import ContactFormRequest
from app.utils.email_service import send_email
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


def generate_contact_email_html(name: str, email: str, phone: str, message: str) -> str:
    """
    Generate professional HTML email content for contact form submissions
    
    Args:
        name: Full name of the contact
        email: Email address of the contact
        phone: Phone number of the contact
        message: Message from the contact
    
    Returns:
        str: Formatted HTML email content
    """
    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            body {{
                font-family: Arial, Helvetica, sans-serif;
                line-height: 1.6;
                color: #333333;
                margin: 0;
                padding: 0;
                background-color: #f5f5f5;
            }}
            .email-container {{
                max-width: 600px;
                margin: 30px auto;
                background-color: #ffffff;
                border: 1px solid #dddddd;
            }}
            .email-header {{
                background-color: #2c3e50;
                color: #ffffff;
                padding: 25px 30px;
                border-bottom: 3px solid #3498db;
            }}
            .email-header h1 {{
                margin: 0;
                font-size: 22px;
                font-weight: normal;
            }}
            .email-body {{
                padding: 35px 30px;
            }}
            .field-group {{
                margin-bottom: 20px;
            }}
            .field-label {{
                font-size: 13px;
                font-weight: bold;
                color: #555555;
                margin-bottom: 6px;
                display: block;
            }}
            .field-value {{
                font-size: 15px;
                color: #333333;
                padding: 10px 12px;
                background-color: #fafafa;
                border: 1px solid #e0e0e0;
                border-radius: 3px;
            }}
            .field-value a {{
                color: #3498db;
                text-decoration: none;
            }}
            .message-content {{
                font-size: 15px;
                color: #333333;
                padding: 12px;
                background-color: #fafafa;
                border: 1px solid #e0e0e0;
                border-radius: 3px;
                white-space: pre-wrap;
                word-wrap: break-word;
                min-height: 60px;
            }}
            .divider {{
                height: 1px;
                background-color: #dddddd;
                margin: 25px 0;
            }}
            .email-footer {{
                background-color: #f8f8f8;
                padding: 20px 30px;
                text-align: center;
                font-size: 12px;
                color: #777777;
                border-top: 1px solid #dddddd;
            }}
            .email-footer p {{
                margin: 5px 0;
            }}
        </style>
    </head>
    <body>
        <div class="email-container">
            <div class="email-header">
                <h1>New Contact Form Submission</h1>
            </div>
            
            <div class="email-body">
                <div class="field-group">
                    <span class="field-label">Full Name</span>
                    <div class="field-value">{name}</div>
                </div>
                
                <div class="field-group">
                    <span class="field-label">Email Address</span>
                    <div class="field-value"><a href="mailto:{email}">{email}</a></div>
                </div>
                
                <div class="field-group">
                    <span class="field-label">Phone Number</span>
                    <div class="field-value"><a href="tel:{phone}">{phone}</a></div>
                </div>
                
                <div class="divider"></div>
                
                <div class="field-group">
                    <span class="field-label">Message</span>
                    <div class="message-content">{message}</div>
                </div>
            </div>
            
            <div class="email-footer">
                <p>This message was sent from the ONAQT contact form.</p>
                <p>Please respond to the inquiry at your earliest convenience.</p>
            </div>
        </div>
    </body>
    </html>
    """


@router.post("/landing/send/info")
async def send_contact_info(request: ContactFormRequest):
    """
    Send contact form information via email to ONAQT Admin
    """
    try:
        # Prepare email content
        name = request.full_name
        email = request.email
        phone = request.phone_number
        message = request.message

        subject = f"New Contact Inquiry from {name}"
        html_content = generate_contact_email_html(name, email, phone, message)

        # Send email to admin
        email_sent = send_email(
            to_email="info@atvantiq.com",
            to_name="ONAQT Admin",
            subject=subject,
            html_content=html_content,
        )

        if email_sent:
            return SuccessResponse(
                code=200,
                message="Thank you for reaching out! Your message has been received and our team will get back to you within 24-48 hours.",
            )
        else:
            return ErrorResponse(
                code=500, message="Failed to send email. Please try again later."
            )

    except Exception as e:
        return ErrorResponse(code=500, message=f"An error occurred: {str(e)}")
