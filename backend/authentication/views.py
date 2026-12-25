import random
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.db import models
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework_simplejwt.tokens import RefreshToken
from .models import OtpRecord
from .serializers import UserSerializer
from jobs.models import Job
from customers.models import CustomerProfile
from employees.models import EmployeeProfile


from datetime import timedelta

from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password
from rest_framework_simplejwt.tokens import RefreshToken

from .otp_utils import (
    generate_otp,
    send_email_otp,
    send_sms_otp
)


User = get_user_model()

def get_tokens_for_user(user):
    refresh = RefreshToken.for_user(user)
    # Add custom claims
    refresh["role"] = user.role
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }

class LoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        role = request.data.get("role")
        username_or_id = request.data.get("username", "").strip()
        password = request.data.get("password")
        job_sheet_no = request.data.get("job_sheet_no")
        otp_code = request.data.get("otp_code")

        if not role:
            return Response({"error": "Role is required"}, status=status.HTTP_400_BAD_REQUEST)

        # 1. OWNER / EMPLOYEE (Password-based login)
        if role in ["owner", "employee"]:
            if not username_or_id or not password:
                return Response({"error": "Username/ID and password are required"}, status=status.HTTP_400_BAD_REQUEST)

            # Find user
            user = None
            if role == "owner":
                # Owner can login by username 'owner', mobile, or email
                user = User.objects.filter(role="owner").filter(
                    models.Q(username__iexact=username_or_id) |
                    models.Q(mobile=username_or_id) |
                    models.Q(email__iexact=username_or_id)
                ).first()
            else:
                # Employee can login by employee_id, username, mobile, email
                # Check EmployeeProfile first
                emp_profile = EmployeeProfile.objects.filter(
                    models.Q(employee_id__iexact=username_or_id) |
                    models.Q(user__username__iexact=username_or_id) |
                    models.Q(user__mobile=username_or_id) |
                    models.Q(user__email__iexact=username_or_id)
                ).first()
                if emp_profile:
                    if emp_profile.suspended:
                        return Response({"error": "Account suspended. Contact owner."}, status=status.HTTP_403_FORBIDDEN)
                    user = emp_profile.user

            if not user or not user.check_password(password):
                return Response({"error": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)

            tokens = get_tokens_for_user(user)
            return Response({
                "tokens": tokens,
                "user": UserSerializer(user).data
            }, status=status.HTTP_200_OK)

        # 2. CUSTOMER
        elif role == "customer":
            if not username_or_id:
                return Response({"error": "Mobile or Email is required"}, status=status.HTTP_400_BAD_REQUEST)

            user = User.objects.filter(role="customer").filter(
                models.Q(mobile=username_or_id) | models.Q(email__iexact=username_or_id)
            ).first()

            if not user:
                return Response({"error": "Customer account not found"}, status=status.HTTP_404_NOT_FOUND)

            # Case A: Job Sheet login
            if job_sheet_no:
                job = Job.objects.filter(job_sheet_no__iexact=job_sheet_no, customer=user).first()
                if not job:
                    return Response({"error": "Job sheet not found or does not belong to this customer"}, status=status.HTTP_404_NOT_FOUND)
                
                tokens = get_tokens_for_user(user)
                return Response({
                    "tokens": tokens,
                    "user": UserSerializer(user).data
                }, status=status.HTTP_200_OK)

            # Case B: OTP login
            elif otp_code:
                # Verify OTP
                ten_minutes_ago = timezone.now() - timedelta(minutes=10)
                otp_rec = OtpRecord.objects.filter(
                    mobile=user.mobile,
                    code=otp_code,
                    purpose="login",
                    is_verified=False,
                    created_at__gte=ten_minutes_ago
                ).last()

                if not otp_rec:
                    return Response({"error": "Invalid or expired OTP"}, status=status.HTTP_400_BAD_REQUEST)

                otp_rec.is_verified = True
                otp_rec.save()

                tokens = get_tokens_for_user(user)
                return Response({
                    "tokens": tokens,
                    "user": UserSerializer(user).data
                }, status=status.HTTP_200_OK)

            else:
                return Response({"error": "Provide either job sheet number or OTP code to login"}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"error": "Invalid role"}, status=status.HTTP_400_BAD_REQUEST)


class SendOtpView(APIView):

    permission_classes = [permissions.AllowAny]

    def post(self, request):

        identifier = request.data.get("identifier", "").strip()
        purpose = request.data.get("purpose", "login")

        if purpose != "login":
            return Response(
                {"error": "Unsupported OTP purpose"},
                status=400
            )

        if not identifier:
            return Response(
                {"error": "Mobile or email is required"},
                status=400
            )

        # Automatically identify channel
        if "@" in identifier:

            channel = "email"

            user = User.objects.filter(
                email__iexact=identifier,
                role="customer"
            ).first()

            destination = user.email if user else None

        else:

            channel = "sms"

            user = User.objects.filter(
                mobile=identifier,
                role="customer"
            ).first()

            destination = user.mobile if user else None

        if not user or not destination:

            return Response(
                {"error": "Customer account not found"},
                status=404
            )

        # Resend cooldown: 60 seconds
        recent = OtpRecord.objects.filter(
            mobile=user.mobile or "",
            email=user.email or "",
            purpose="login",
            created_at__gte=timezone.now() - timedelta(seconds=60)
        ).exists()

        if recent:

            return Response(
                {"error": "Please wait 60 seconds before requesting another OTP"},
                status=429
            )

        # Maximum 3 requests per hour
        hourly_count = OtpRecord.objects.filter(
            mobile=user.mobile or "",
            email=user.email or "",
            purpose="login",
            created_at__gte=timezone.now() - timedelta(hours=1)
        ).count()

        if hourly_count >= 3:

            return Response(
                {"error": "OTP request limit reached. Try again later."},
                status=429
            )

        otp = generate_otp()

        otp_record = OtpRecord.objects.create(

            mobile=user.mobile or "",

            email=user.email or "",

            channel=channel,

            code_hash=make_password(otp),

            purpose="login",

            expires_at=timezone.now() + timedelta(minutes=5)

        )

        try:

            if channel == "email":

                send_email_otp(destination, otp)

            else:

                send_sms_otp(destination, otp)

        except Exception:

            otp_record.delete()

            return Response(
                {"error": "Unable to send OTP. Please try again."},
                status=503
            )

        return Response({

            "message": f"OTP sent successfully through {channel}",

            "channel": channel,

            "expires_in": 300

        }, status=200)


class VerifyOtpView(APIView):

    permission_classes = [permissions.AllowAny]

    def post(self, request):

        identifier = request.data.get("identifier", "").strip()
        otp_code = request.data.get("otp_code", "").strip()
        purpose = request.data.get("purpose", "login")

        if not identifier or not otp_code:

            return Response(
                {"error": "Identifier and OTP are required"},
                status=400
            )

        if purpose != "login":

            return Response(
                {"error": "Unsupported OTP purpose"},
                status=400
            )

        if "@" in identifier:

            lookup = OtpRecord.objects.filter(
                email__iexact=identifier,
                channel="email"
            )

            user = User.objects.filter(
                email__iexact=identifier,
                role="customer"
            ).first()

        else:

            lookup = OtpRecord.objects.filter(
                mobile=identifier,
                channel="sms"
            )

            user = User.objects.filter(
                mobile=identifier,
                role="customer"
            ).first()

        if not user:

            return Response(
                {"error": "Customer not found"},
                status=404
            )

        otp_record = lookup.filter(
            purpose="login",
            is_verified=False,
            expires_at__gt=timezone.now()
        ).order_by("-created_at").first()

        if not otp_record:

            return Response(
                {"error": "OTP expired or not found"},
                status=400
            )

        if otp_record.attempts >= 5:

            return Response(
                {"error": "Maximum OTP attempts exceeded"},
                status=429
            )

        if not check_password(
            otp_code,
            otp_record.code_hash
        ):

            otp_record.attempts += 1
            otp_record.save(update_fields=["attempts"])

            return Response(
                {"error": "Incorrect OTP"},
                status=400
            )

        otp_record.is_verified = True
        otp_record.save(update_fields=["is_verified"])

        # Generate JWT
        tokens = get_tokens_for_user(user)

        return Response({

            "message": "OTP verified successfully",

            "tokens": tokens,

            "user": UserSerializer(user).data

        }, status=200)

class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
