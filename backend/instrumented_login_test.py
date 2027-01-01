"""Instrument the failing login test to understand the root cause."""
import sys
sys.path.insert(0, '.')

from pathlib import Path
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from app.database import Base
from app.models import User, RateLimitBucket
from app.services.auth_service import hash_password
from app.services.rate_limit_service import hash_identifier, consume_limit
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from app.database import get_db
from app.config import get_settings as get_settings_func

tmp_path = Path('/tmp/instrumented-login')
if tmp_path.exists():
    import shutil
    shutil.rmtree(tmp_path)
tmp_path.mkdir(parents=True)

settings = Settings(
    _env_file=None,
    environment='test',
    database_url=f'sqlite+pysqlite:///{tmp_path}/test.db',
    jwt_secret_key='auth-test-secret-that-is-long-enough-and-not-a-placeholder',
    cors_allow_origins=['http://localhost:5173'],
    rate_limit_login_ip_limit=100,
    rate_limit_login_account_limit=3,
)

print('Settings created OK')
print(f'  rate_limit_login_ip_limit = {settings.rate_limit_login_ip_limit}')
print(f'  rate_limit_login_account_limit = {settings.rate_limit_login_account_limit}')
print(f'  rate_limit_login_ip_window_seconds = {settings.rate_limit_login_ip_window_seconds}')
print(f'  rate_limit_login_account_window_seconds = {settings.rate_limit_login_account_window_seconds}')
print()

engine = create_engine(settings.get_database_url())
Base.metadata.create_all(engine)

# Create user
with Session(engine) as db:
    user = User(
        email='student@example.edu',
        password_hash=hash_password('correct horse battery staple'),
        display_name='Student',
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    print(f'User created: id={user.id}, email={user.email}')
print()

# Setup app
app_obj = create_app(settings)

def override_get_db():
    with Session(engine) as db:
        yield db

app_obj.dependency_overrides[get_db] = override_get_db
app_obj.dependency_overrides[get_settings_func] = lambda: settings

client = TestClient(app_obj, client=('203.0.113.10', 50000))

# Check bucket state BEFORE any requests
with Session(engine) as db:
    client_ip = '203.0.113.10'
    normalized_email = 'student@example.edu'
    
    ip_bucket_key = hash_identifier(settings, 'auth_login_ip', client_ip)
    account_bucket_key = hash_identifier(settings, 'auth_login_account', client_ip, normalized_email)
    
    print(f'IP bucket key: {ip_bucket_key[:16]}...')
    print(f'Account bucket key: {account_bucket_key[:16]}...')
    
    ip_bucket = db.scalar(select(RateLimitBucket).where(RateLimitBucket.bucket_key == ip_bucket_key))
    account_bucket = db.scalar(select(RateLimitBucket).where(RateLimitBucket.bucket_key == account_bucket_key))
    
    print(f'IP bucket before requests: hit_count={ip_bucket.hit_count if ip_bucket else "None"}')
    print(f'Account bucket before requests: hit_count={account_bucket.hit_count if account_bucket else "None"}')
print()

# Now make requests
wrong = {'email': 'student@example.edu', 'password': 'wrong password'}
correct = {'email': 'student@example.edu', 'password': 'correct horse battery staple'}

print('--- Request 1: wrong password ---')
resp = client.post('/api/v1/auth/login', json=wrong)
print(f'Status: {resp.status_code}')
print()

print('--- Request 2: wrong password ---')
resp = client.post('/api/v1/auth/login', json=wrong)
print(f'Status: {resp.status_code}')
print()

print('--- Request 3: correct password ---')
resp = client.post('/api/v1/auth/login', json=correct)
print(f'Status: {resp.status_code}')
print()

# Check bucket state AFTER requests
with Session(engine) as db:
    ip_bucket = db.scalar(select(RateLimitBucket).where(RateLimitBucket.bucket_key == ip_bucket_key))
    account_bucket = db.scalar(select(RateLimitBucket).where(RateLimitBucket.bucket_key == account_bucket_key))
    
    print(f'IP bucket after requests: hit_count={ip_bucket.hit_count if ip_bucket else "None"}, expires_at={ip_bucket.expires_at if ip_bucket else "None"}')
    print(f'Account bucket after requests: hit_count={account_bucket.hit_count if account_bucket else "None"}, expires_at={account_bucket.expires_at if account_bucket else "None"}')
