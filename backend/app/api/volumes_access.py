"""Who may call the /volumes routes, and the logger they write to.

The role checks the volume route handlers take as their `current_user`
dependency (app.api.auth.RoleChecker): administrators and operators,
administrators, operators and reviewers for the routes that only read, and
administrators. A test that stands in for a role overrides these objects in
app.dependency_overrides, so every volumes module imports them from here.

The logger keeps the name app.api.volumes, so every line the volume routes
write carries the same name whichever module the handler sits in.

The routes themselves are registered in app.api.volumes.

Version: 0.5.0
"""

import logging

from app.api.auth import RoleChecker



logger = logging.getLogger("app.api.volumes")


allow_contributor = RoleChecker(["admin", "operator"])


allow_read_only = RoleChecker(["admin", "operator", "reviewer"])


allow_admin = RoleChecker(["admin"])
