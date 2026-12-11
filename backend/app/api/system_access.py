"""Who may call the /system routes, and the logger they write to.

The role checks the system route handlers take as their `current_user`
dependency (app.api.auth.RoleChecker): reviewers and up for the routes that
only read, administrators, and administrators and operators. A test that
stands in for a role overrides these objects in app.dependency_overrides,
so every system module imports them from here.

The logger keeps the name app.api.system, so every line the system routes
write carries the same name whichever module the handler sits in.

The routes themselves are registered in app.api.system.

Version: 0.5.0
"""

import logging


from app.api.auth import RoleChecker



logger = logging.getLogger("app.api.system")


allow_read_only = RoleChecker(["admin", "operator", "reviewer"])


allow_admin     = RoleChecker(["admin"])


allow_contributor = RoleChecker(["admin", "operator"])
