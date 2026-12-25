from supabase import create_client

from app.settings import settings


def get_storage_client():
    supabase_url = settings.supabase_url
    service_role_key = settings.supabase_service_role_key
    if not supabase_url or not service_role_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set")
    return create_client(supabase_url, service_role_key)
