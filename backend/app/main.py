from fastapi import FastAPI

from app.api.access_requests import router as access_router
from app.api.admin import router as admin_router
from app.api.assistant import router as assistant_router
from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.company import router as company_router
from app.api.health import router as health_router
from app.api.knowledge import router as knowledge_router
from app.api.leave import router as leave_router
from app.api.tickets import router as tickets_router
from app.core.config import settings
from app.core.errors import install_error_handlers
from app.core.request_context import RequestIdMiddleware
from app.web import mount_frontend

app = FastAPI(title=settings.app_name)
install_error_handlers(app)
app.add_middleware(RequestIdMiddleware)
app.include_router(company_router, prefix="/api/v1")
app.include_router(health_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(audit_router, prefix="/api/v1")
app.include_router(knowledge_router, prefix="/api/v1")
app.include_router(leave_router, prefix="/api/v1")
app.include_router(assistant_router, prefix="/api/v1")
app.include_router(tickets_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(access_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
mount_frontend(app)
