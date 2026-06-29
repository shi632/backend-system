import os

from dotenv import load_dotenv

# load_dotenv()
env = os.getenv("ENV", "development")
if env == "production":
    load_dotenv(".env.production")
elif env == "beta":
    load_dotenv(".env.beta")
elif env == "demo":
    # Demo reuses the dev databases but with DB_SCHEMA=demo (see .env.demo).
    load_dotenv(".env.demo")
else:
    load_dotenv(".env.development")

raw_origins = os.getenv("ALLOWED_ORIGINS")
origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]

# ── Zoho Books integration ──
# 4 env vars required. The refresh_token is NOT in env — it's obtained
# via the one-time OAuth handshake and stored in the zoho_credentials
# table (see app/crud/vendors/zoho_oauth.py).
ZOHO_CLIENT_ID = os.getenv("ZOHO_CLIENT_ID")
ZOHO_CLIENT_SECRET = os.getenv("ZOHO_CLIENT_SECRET")
ZOHO_ORGANIZATION_ID = os.getenv("ZOHO_ORGANIZATION_ID")
ZOHO_REDIRECT_URI = os.getenv("ZOHO_REDIRECT_URI")
ZOHO_API_DOMAIN = os.getenv("ZOHO_API_DOMAIN", "https://www.zohoapis.in")
ZOHO_ACCOUNTS_DOMAIN = os.getenv("ZOHO_ACCOUNTS_DOMAIN", "https://accounts.zoho.in")

# Zoho chart-of-accounts id used for every vendor-bill line item — both
# work-assignment bills and trip bills post under the same Subcontractor
# account. Look this up once on Zoho Books (Accountant → Chart of Accounts
# → "Subcontractor") and put the account_id into the env file.
ZOHO_SUBCONTRACTOR_ACCOUNT_ID = os.getenv("ZOHO_SUBCONTRACTOR_ACCOUNT_ID")

# Shared secret token for Zoho webhook verification.
# Configure the same value as a query param (`?token=...`) or header
# (`X-Zoho-Webhook-Token: ...`) on every Zoho workflow rule webhook.
ZOHO_WEBHOOK_SECRET = os.getenv("ZOHO_WEBHOOK_SECRET")
