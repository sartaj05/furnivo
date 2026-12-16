import os


def deployment_checks(config):
    environment = str(config.get('ENVIRONMENT', 'development')).lower()
    production_like = environment in {'staging', 'production'}
    e2e_required = production_like and os.getenv('REQUIRE_E2E_CHECKS', 'true').lower() == 'true'
    secret = str(config.get('SECRET_KEY', ''))
    jwt_secret = str(config.get('JWT_SECRET_KEY', ''))
    database_url = str(config.get('SQLALCHEMY_DATABASE_URI', ''))
    payment_provider = os.getenv('PAYMENT_PROVIDER', 'demo').lower()
    payment_configured = (payment_provider == 'stripe' and bool(os.getenv('STRIPE_SECRET_KEY'))) or (payment_provider == 'razorpay' and bool(os.getenv('RAZORPAY_KEY_ID') and os.getenv('RAZORPAY_KEY_SECRET')))
    payment_webhook_configured = bool(os.getenv('STRIPE_WEBHOOK_SECRET') if payment_provider == 'stripe' else os.getenv('RAZORPAY_WEBHOOK_SECRET') if payment_provider == 'razorpay' else os.getenv('PAYMENT_WEBHOOK_SECRET'))
    payment_refunds_configured = os.getenv('PAYMENT_LIVE_REFUNDS', 'false').lower() == 'true'
    subscription_billing_configured = bool(os.getenv('STRIPE_SECRET_KEY') and os.getenv('STRIPE_PRICE_GROWTH') and os.getenv('STRIPE_PRICE_SCALE'))
    notification_email_configured = bool(os.getenv('NOTIFICATION_EMAIL_URL') or os.getenv('SMTP_HOST'))
    notification_whatsapp_configured = bool(os.getenv('WHATSAPP_WEBHOOK_URL') or (os.getenv('TWILIO_ACCOUNT_SID') and os.getenv('TWILIO_AUTH_TOKEN') and os.getenv('TWILIO_WHATSAPP_FROM')))
    notification_webhook_configured = bool(os.getenv('NOTIFICATION_WEBHOOK_SECRET'))
    cloud_storage_configured = bool(config.get('CLOUDINARY_URL'))
    durable_backups_configured = bool(os.getenv('BACKUP_S3_BUCKET'))
    checks = [
        {'name': 'Application secrets', 'ok': len(secret) >= 32 and len(jwt_secret) >= 32 and 'change-before-production' not in secret, 'detail': 'SECRET_KEY and JWT_SECRET_KEY must be long, private values.'},
        {'name': 'Seed policy', 'ok': not production_like or not config.get('AUTO_SEED', True), 'detail': 'AUTO_SEED should be false outside development.'},
        {'name': 'Database', 'ok': not production_like or not database_url.startswith('sqlite:'), 'detail': 'Use PostgreSQL or MySQL for staging and production.'},
        {'name': 'Frontend origins', 'ok': not production_like or '*' not in config.get('FRONTEND_ORIGINS', []), 'detail': 'Restrict CORS to the deployed frontend origin.'},
        {'name': 'Live payment provider', 'ok': not production_like or payment_configured, 'detail': 'Set PAYMENT_PROVIDER to stripe or razorpay and configure its server-side credentials.'},
        {'name': 'Payment webhooks', 'ok': not production_like or payment_webhook_configured, 'detail': 'Configure the selected provider webhook secret before accepting live payments.'},
        {'name': 'Live refunds', 'ok': not production_like or payment_refunds_configured, 'detail': 'Enable PAYMENT_LIVE_REFUNDS after provider refund testing is complete.'},
        {'name': 'SaaS subscription billing', 'ok': not production_like or subscription_billing_configured, 'detail': 'Configure Stripe Billing credentials and recurring Growth/Scale price ids.'},
        {'name': 'Notification email delivery', 'ok': not production_like or notification_email_configured, 'detail': 'Configure NOTIFICATION_EMAIL_URL or SMTP_HOST for transactional email delivery.'},
        {'name': 'Notification WhatsApp delivery', 'ok': not production_like or notification_whatsapp_configured, 'detail': 'Configure WHATSAPP_WEBHOOK_URL or the Twilio WhatsApp credentials for WhatsApp delivery.'},
        {'name': 'Notification delivery callbacks', 'ok': not production_like or notification_webhook_configured, 'detail': 'Set NOTIFICATION_WEBHOOK_SECRET before accepting provider delivery callbacks.'},
        {'name': 'Durable object storage', 'ok': not production_like or cloud_storage_configured, 'detail': 'Configure CLOUDINARY_URL so production uploads do not use ephemeral local storage.'},
        {'name': 'Durable database backups', 'ok': not production_like or durable_backups_configured, 'detail': 'Configure BACKUP_S3_BUCKET for encrypted, retained backup copies outside the web service.'},
        {'name': 'Playwright smoke target', 'ok': not e2e_required or bool(os.getenv('E2E_BASE_URL')), 'detail': 'Set E2E_BASE_URL so the deployment pipeline can run browser smoke tests against the deployed frontend.'},
    ]
    return {'environment': environment, 'ready': all(item['ok'] for item in checks), 'checks': checks, 'mode': 'api'}
