# Version: 0.5.0

from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Boolean, DateTime, CheckConstraint, Index, false, text

from app.core.db import Base

USER_LANGUAGE_CHECK = "language IN ('es','en')"
USER_ROLE_CHECK = "role IN ('admin','operator','reviewer','testing','quick_scan')"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(150), unique=True, index=True, nullable=False)
    # Optional: the appliance runs offline and nothing verifies an address
    # (NEH-162). PostgreSQL treats NULLs as distinct in a unique index, so
    # several users without an email are allowed.
    email = Column(String(255), unique=True, index=True, nullable=True)
    hashed_password = Column(String(255), nullable=False)
    # admin, operator, reviewer, or testing: the unit's one testing account
    # (app.core.testing_space), which no role allowlist admits; or quick_scan,
    # a quick-scan-only account, which an administrator gives on the Users page.
    role = Column(String(50), default="reviewer", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    # The account's session generation: every token carries it as `ver` (0 when
    # absent), and a token whose `ver` differs is refused (app.api.auth).
    token_version = Column(Integer, default=0, server_default=text("0"), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    # The account's own language, `es` or `en`; null until the user chooses
    # one (PUT /users/me/language). The first account takes the language
    # chosen for the unit at first run.
    language = Column(String(2), nullable=True)
    # When the account last signed in successfully (POST /auth/login), naive
    # UTC as created_at; null for an account that has never signed in, or not
    # since this column was added. A refused sign-in leaves it as it was.
    last_login_at = Column(DateTime, nullable=True)
    # Whether an administrator or an operator may take quick-scan pictures
    # (app.core.quick_scan); off until an administrator switches it on
    # (PATCH /auth/users/{user_id}/quick-scan). Cleared when the account
    # becomes a reviewer. Never sent to Fisqua.
    quick_scan = Column(Boolean, default=False, server_default=false(), nullable=False)

    __table_args__ = (
        CheckConstraint(USER_ROLE_CHECK, name='check_user_role'),
        CheckConstraint(USER_LANGUAGE_CHECK, name='check_user_language'),
        # At most one account has the testing role.
        Index('uq_users_one_testing_account', 'role', unique=True,
              postgresql_where=text("role = 'testing'"), sqlite_where=text("role = 'testing'")),
    )
