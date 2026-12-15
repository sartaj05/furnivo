"""Transactional email delivery for account verification and recovery."""

import json
import os
import smtplib
import urllib.request
from email.message import EmailMessage


def auth_email_configured():
    return bool(
        os.getenv('AUTH_EMAIL_URL')
        or os.getenv('NOTIFICATION_EMAIL_URL')
        or os.getenv('SMTP_HOST')
    )


def send_auth_email(recipient, subject, text):
    """Send a security email through the configured HTTP provider or SMTP."""
    provider_url = os.getenv('AUTH_EMAIL_URL') or os.getenv('NOTIFICATION_EMAIL_URL')
    if provider_url:
        payload = json.dumps({
            'to': recipient,
            'subject': subject,
            'text': text,
        }).encode()
        headers = {'Content-Type': 'application/json'}
        token = os.getenv('AUTH_EMAIL_TOKEN') or os.getenv('NOTIFICATION_EMAIL_TOKEN')
        if token:
            headers['Authorization'] = f'Bearer {token}'
        request = urllib.request.Request(provider_url, data=payload, headers=headers, method='POST')
        with urllib.request.urlopen(request, timeout=10) as response:
            if response.status >= 300:
                raise RuntimeError(f'Authentication email provider returned HTTP {response.status}.')
        return {'provider': 'http'}

    host = os.getenv('SMTP_HOST')
    if not host:
        raise RuntimeError('Authentication email delivery is not configured.')
    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = os.getenv('AUTH_FROM_EMAIL') or os.getenv('NOTIFICATION_FROM_EMAIL', 'security@furnivo.local')
    message['To'] = recipient
    message.set_content(text)
    with smtplib.SMTP(host, int(os.getenv('SMTP_PORT', '587')), timeout=10) as smtp:
        if os.getenv('SMTP_TLS', 'true').lower() == 'true':
            smtp.starttls()
        if os.getenv('SMTP_USERNAME'):
            smtp.login(os.getenv('SMTP_USERNAME'), os.getenv('SMTP_PASSWORD', ''))
        smtp.send_message(message)
    return {'provider': 'smtp'}
