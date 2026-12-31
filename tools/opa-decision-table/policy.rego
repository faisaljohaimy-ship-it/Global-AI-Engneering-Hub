package f1.policy

import rego.v1

default allow := false

allow if {
    input.role in object.get(data.f1_fixture.allowed_roles, input.action, [])
}
