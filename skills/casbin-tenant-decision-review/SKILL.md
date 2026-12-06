---
name: casbin-tenant-decision-review
description: Audit synthetic tenant-scoped authorization fixtures with fixed PyCasbin role membership and explicit deny precedence.
license: MIT
---

1. Confirm a synthetic JSON fixture with memberships (subject, role, tenant), rules (role, tenant, resource, action, effect), and checks (subject, tenant, resource, action, expected). Include a matching allow, an explicit deny, and an otherwise matching rule in a different tenant.
2. Verify the private PyCasbin and simpleeval runtime pins. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/casbin-tenant-decisions/check.py WORKSPACE TABLE_JSON. The adapter accepts only fixture data and loads a fixed matcher.
3. Report failing case positions and expected versus actual decisions. Exit 0 matches all expectations, exit 1 finds a mismatch, and exit 2 reports invalid scope, data or runtime.
4. Keep the result scoped to exact matching in the synthetic tenant table. This review does not change deployed authorization or verify live requests.
