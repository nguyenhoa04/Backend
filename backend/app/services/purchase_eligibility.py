"""Ordered policy blockers; no monetary movement or independently inferred UI state."""
def policy_blockers(*, enabled, unpaid, debt_total, balance, minimum, accepted, require_minimum=True):
    reasons = []
    if unpaid:
        reasons.append("UNPAID_ORDER_EXISTS")
    # Disabling new checkout debt creation must never forgive existing debt.
    if debt_total:
        reasons.append("OUTSTANDING_DEBT")
    if require_minimum and balance is not None and balance < minimum:
        reasons.append("INSUFFICIENT_BALANCE_TO_UNLOCK")
    if enabled and not accepted:
        reasons.append("TERMS_REQUIRED")
    return {"blockers": reasons, "primary_reason": reasons[0] if reasons else None,
            "reason": reasons[0] if reasons else None, "terms_required": enabled and not accepted}
