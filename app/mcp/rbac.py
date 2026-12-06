from app.core.exceptions import ForbiddenError
from app.core.security import AuthenticatedUser

ROLE_ALLOWED_TOOLS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"get_ruc", "search_rucs"}),
    "operator": frozenset({"get_ruc", "search_rucs", "create_ruc", "update_ruc"}),
    "admin": frozenset({"get_ruc", "search_rucs", "create_ruc", "update_ruc", "delete_ruc"}),
}


def allowed_tools_for_role(role: str) -> frozenset[str]:
    """Return the set of MCP tool names authorized for the given role."""
    return ROLE_ALLOWED_TOOLS.get(role, frozenset())


def is_tool_allowed(role: str, tool_name: str) -> bool:
    """Check whether the role has permission to invoke tool_name."""
    return tool_name in allowed_tools_for_role(role)


def require_tool_permission(user: AuthenticatedUser, tool_name: str) -> None:
    """Raise ForbiddenError if user's role is not authorized for tool_name."""
    if not is_tool_allowed(user.role, tool_name):
        raise ForbiddenError(
            f"El rol '{user.role}' no tiene permisos para ejecutar la herramienta '{tool_name}'"
        )
