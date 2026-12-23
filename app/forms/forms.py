"""Flask-WTF forms with CSRF protection for TapCash web views."""

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    PasswordField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional


class RegisterForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=30)])
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    referral_code = StringField("Referral Code (Optional)", validators=[Optional(), Length(max=16)])
    accept_terms = BooleanField(
        "I agree to the Terms, Privacy Policy, and Responsible Earning Disclosures",
        validators=[DataRequired(message="You must accept the terms to register.")],
    )


class LoginForm(FlaskForm):
    identifier = StringField("Username or Email", validators=[DataRequired(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired(), Length(max=128)])
    remember_me = BooleanField("Keep me signed in")


class ResetRequestForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])


class ResetPasswordForm(FlaskForm):
    password = PasswordField("New Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )


class MFAVerifyForm(FlaskForm):
    code = StringField("6-Digit Authenticator Code", validators=[DataRequired(), Length(min=6, max=8)])


class WithdrawalForm(FlaskForm):
    amount_php = StringField("Amount (PHP)", validators=[DataRequired(), Length(max=20)])
    method_code = SelectField(
        "Payment Method",
        choices=[("gcash", "GCash"), ("maya", "Maya")],
        validators=[DataRequired()],
    )
    account_name = StringField("Account Holder Name", validators=[DataRequired(), Length(min=2, max=120)])
    account_number = StringField("GCash / Maya Mobile Number", validators=[DataRequired(), Length(min=10, max=20)])
    confirmed = BooleanField(
        "I confirm that the account name and mobile number above are accurate and belong to me.",
        validators=[DataRequired(message="Please confirm your payout details.")],
    )


class ProfileForm(FlaskForm):
    display_name = StringField("Display Name", validators=[Optional(), Length(max=80)])
    full_name = StringField("Full Legal Name", validators=[Optional(), Length(max=120)])
    phone_number = StringField("Mobile Number", validators=[Optional(), Length(max=32)])
    bio = TextAreaField("Bio", validators=[Optional(), Length(max=400)])
    email_notifications = BooleanField("Receive email notifications")


class SupportTicketForm(FlaskForm):
    email = StringField("Contact Email", validators=[DataRequired(), Email(), Length(max=255)])
    subject = StringField("Subject", validators=[DataRequired(), Length(min=3, max=160)])
    category = SelectField(
        "Category",
        choices=[
            ("general", "General Inquiry"),
            ("account", "Account & Verification"),
            ("game", "Tap Game & Rewards"),
            ("bot", "ClickerBot Marketplace"),
            ("withdrawal", "Withdrawals & Payouts"),
            ("referral", "Referral Program"),
            ("security", "Security / Fraud Report"),
        ],
        validators=[DataRequired()],
    )
    message = TextAreaField("Message", validators=[DataRequired(), Length(min=10, max=4000)])
