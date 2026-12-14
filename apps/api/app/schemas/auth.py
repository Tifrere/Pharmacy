from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.password_policy import validate_password


class RegisterTenantIn(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=200)
    tenant_slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9-]+$")
    admin_email: EmailStr
    admin_password: str = Field(min_length=10, max_length=128)
    admin_full_name: str = Field(min_length=2, max_length=200)

    @field_validator("admin_password")
    @classmethod
    def _strong(cls, v: str) -> str:
        errors = validate_password(v)
        if errors:
            raise ValueError("Mot de passe trop faible : " + ", ".join(errors))
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    tenant_slug: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class MeOut(BaseModel):
    id: str
    tenant_id: str
    email: str
    full_name: str
    roles: list[str]


class InviteUserIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    roles: list[str] = Field(min_length=1)

    @field_validator("roles")
    @classmethod
    def _valid_roles(cls, v: list[str]) -> list[str]:
        allowed = {"admin", "pharmacist", "stock_manager", "cashier", "auditor"}
        bad = set(v) - allowed
        if bad:
            raise ValueError(f"Rôles inconnus : {', '.join(sorted(bad))}")
        return v


class AcceptInviteIn(BaseModel):
    token: str
    password: str = Field(min_length=10, max_length=128)

    @field_validator("password")
    @classmethod
    def _strong(cls, v: str) -> str:
        errors = validate_password(v)
        if errors:
            raise ValueError("Mot de passe trop faible : " + ", ".join(errors))
        return v


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    roles: list[str]
    is_active: bool
    last_login_at: str | None = None


class UpdateUserIn(BaseModel):
    full_name: str | None = None
    roles: list[str] | None = None
    is_active: bool | None = None
