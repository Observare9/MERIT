"""Describe local records without granting any execution authority."""

STAGES = ('baseline', 'plan-issued', 'claim-plan', 'outbound-plan', 'plan-received',
          'proposal-issued', 'claim-proposal', 'outbound-proposal', 'submit', 'review')


def describe(actions, verified):
    # Input: a JSON list of exact action strings in journal order, plus an exact bool.
    # Caller checks the chain separately. verified=True means complete independent local validation.
    # Always return (phase, attempt_count, uncertain), even for malformed JSON values.
    # Invalid -> ('invalid', None, True). No exception. Do not mutate input.
    # Legal prefixes: lengths 2,3,4,5,7,8,9,10 only. Steps 6 and 7 are one transaction.
    # phase for each legal length in order: prepared, plan-claimed, plan-pending, approval-needed,
    # proposal-claimed, proposal-pending, rendering, review. Length 10 requires verified is True.
    # All shorter prefixes require verified is False. Never show review for unchecked output.
    # attempt_count = number of outbound-* records, not proof of transmission.
    # uncertain = True only for lengths 3,4,7,8 (claims or pending calls). A claim can be interrupted.
    # Optional terminal suffix on a legal shorter prefix: 'revoke' => stopped, 'expired' => expired,
    # 'deny' => blocked. Preserve attempt_count and uncertainty even after stop or denial.
    # 'context-request' only after length 4 => needs-context, one attempt and uncertain False.
    # Optional single cleanup suffix after revoke/expired/deny only: 'closed-plan' if length 3 or 4,
    # 'closed-proposal' if length 7, 8 or 9. Never allow any other events or suffixes.
    # No extra events after review. No normalizing, coercion or field inference.
    invalid = ('invalid', None, True)
    if type(actions) is not list or type(verified) is not bool or len(actions) > 11:
        return invalid
    if any(type(action) is not str for action in actions):
        return invalid

    length = 0
    for action, stage in zip(actions, STAGES):
        if action != stage:
            break
        length += 1

    phases = {2: 'prepared', 3: 'plan-claimed', 4: 'plan-pending', 5: 'approval-needed',
              7: 'proposal-claimed', 8: 'proposal-pending', 9: 'rendering', 10: 'review'}
    if length not in phases or verified is not (length == 10):
        return invalid

    tail = actions[length:]
    attempts = sum(stage.startswith('outbound-') for stage in STAGES[:length])
    uncertain = length in (3, 4, 7, 8)
    if not tail:
        return phases[length], attempts, uncertain
    if length == 4 and tail == ['context-request']:
        return 'needs-context', attempts, False

    terminals = {'revoke': 'stopped', 'expired': 'expired', 'deny': 'blocked'}
    if length == 10 or tail[0] not in terminals:
        return invalid
    cleanup = []
    if length in (3, 4):
        cleanup = ['closed-plan']
    elif length in (7, 8, 9):
        cleanup = ['closed-proposal']
    if tail[1:] not in ([], cleanup):
        return invalid
    return terminals[tail[0]], attempts, uncertain
