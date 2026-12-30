"""Synthetic retry budget for branch coverage, with no side effects or imports."""


def retry_budget(status):
    budget = 3
    if status == 503:
        budget -= 1
    return budget
