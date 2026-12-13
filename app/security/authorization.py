from fastapi import HTTPException, status

from app.security.authentication import AuthenticatedUser
from app.security.audit import audit_log


def authorize_research_access(
    user: AuthenticatedUser,
    resource_owner_id: str,
    resource_tenant_id: str,
    research_id: str,
    required_role: str = "researcher",
) -> None:
    """Enforces tenant isolation, role-based access, and research ownership validation."""
    if "admin" in user.roles and user.tenant_id == resource_tenant_id:
        return
    if required_role not in user.roles and "admin" not in user.roles:
        audit_log.log(
            "authorization_denied",
            "forbidden_role",
            research_id=research_id,
            user_id=user.user_id,
            tenant_id=user.tenant_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "FORBIDDEN", "message": "Insufficient permissions"}},
        )
    if user.tenant_id != resource_tenant_id or (
        resource_owner_id != user.user_id and "tenant_admin" not in user.roles
    ):
        audit_log.log(
            "authorization_denied",
            "forbidden_ownership",
            research_id=research_id,
            user_id=user.user_id,
            tenant_id=user.tenant_id,
            details={"resource_tenant_id": resource_tenant_id},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "ACCESS_FORBIDDEN", "message": "Not authorized to access this research resource"}},
        )
