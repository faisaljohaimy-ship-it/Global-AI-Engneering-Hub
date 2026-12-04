package f1.policy_test

import rego.v1

import data.f1.policy.allow

test_expected_decision[label] if {
    some item in data.f1_fixture.cases
    label := item.label
    outcome := allow with input as {"role": item.role, "action": item.action}
    outcome == item.allow
}
