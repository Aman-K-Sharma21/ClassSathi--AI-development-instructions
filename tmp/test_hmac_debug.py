import sys
import os
import pytest
from pathlib import Path

os.chdir('D:/CodePlayground/ClassSathi/ClassSathi--AI-development-instructions/backend')
sys.path.insert(0, os.getcwd())

from app.config import Settings

# Test 1: no rate_limit_hmac_secret in production
print("Test 1: production without rate_limit_hmac_secret")
try:
    s = Settings(
        _env_file=None,
        environment='production',
        cookie_secure=True,
        cors_allow_origins=['https://classsathi.example'],
        audio_upload_dir=Path('D:/CodePlayground/ClassSathi/ClassSathi--AI-development-instructions').absolute() / 'classsathi-test-audio',
        jwt_secret_key='auth-test-secret-that-is-long-enough-and-not-a-placeholder',
        email_backend='smtp',
        email_smtp_host='smtp.example.com',
        email_smtp_starttls=True,
        email_from_address='no-reply@example.com',
        password_reset_url_base='https://classsathi.example/reset-password',
    )
    print('  DID NOT RAISE (BUG)')
except Exception as e:
    print(f'  RAISED: {e}')

# Test 2: placeholder rate_limit_hmac_secret in production
print("\nTest 2: production with placeholder rate_limit_hmac_secret")
try:
    s = Settings(
        _env_file=None,
        environment='production',
        cookie_secure=True,
        cors_allow_origins=['https://classsathi.example'],
        audio_upload_dir=Path('D:/CodePlayground/ClassSathi/ClassSathi--AI-development-instructions').absolute() / 'classsathi-test-audio',
        jwt_secret_key='auth-test-secret-that-is-long-enough-and-not-a-placeholder',
        email_backend='smtp',
        email_smtp_host='smtp.example.com',
        email_smtp_starttls=True,
        email_from_address='no-reply@example.com',
        password_reset_url_base='https://classsathi.example/reset-password',
        rate_limit_hmac_secret='placeholder-value-that-is-long-enough-000000',
    )
    print('  DID NOT RAISE (BUG)')
except Exception as e:
    print(f'  RAISED: {e}')

# Test 3: valid long rate_limit_hmac_secret in production
print("\nTest 3: production with valid rate_limit_hmac_secret")
try:
    s = Settings(
        _env_file=None,
        environment='production',
        cookie_secure=True,
        cors_allow_origins=['https://classsathi.example'],
        audio_upload_dir=Path('D:/CodePlayground/ClassSathi/ClassSathi--AI-development-instructions').absolute() / 'classsathi-test-audio',
        jwt_secret_key='auth-test-secret-that-is-long-enough-and-not-a-placeholder',
        email_backend='smtp',
        email_smtp_host='smtp.example.com',
        email_smtp_starttls=True,
        email_from_address='no-reply@example.com',
        password_reset_url_base='https://classsathi.example/reset-password',
        rate_limit_hmac_secret='k' * 48,
    )
    print(f'  RAISED: no - valid: {s.rate_limit_hmac_secret.get_secret_value()}')
except Exception as e:
    print(f'  RAISED: {e}')
