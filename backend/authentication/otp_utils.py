import os
import secrets

from django.conf import settings
from django.core.mail import send_mail
from django.core.exceptions import ImproperlyConfigured


def generate_otp():
    return str(secrets.randbelow(900000) + 100000)


def send_email_otp(email, otp):

    send_mail(
        subject="AMW Customer Verification",
        message=(
            f"Your AMW verification code is {otp}.\n\n"
            "This OTP expires in 5 minutes.\n"
            "Do not share this code with anyone."
        ),
        from_email=settings.EMAIL_HOST_USER,
        recipient_list=[email],
        fail_silently=False,
    )


def send_sms_otp(mobile, otp):

    from twilio.rest import Client

    sid = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    sender = os.getenv("TWILIO_PHONE_NUMBER")

    if not all([sid, token, sender]):
        if settings.DEBUG:
            print(f"AMW DEVELOPMENT SMS OTP for {mobile}: {otp}")
            return

        raise ImproperlyConfigured(
            "SMS gateway credentials are missing."
        )

    client = Client(sid, token)

    client.messages.create(
        body=f"Your AMW verification OTP is {otp}. Valid for 5 minutes.",
        from_=sender,
        to=mobile
    )