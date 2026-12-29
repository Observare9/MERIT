"""Check a completed local assignment. No I/O, imports, execution or side effects."""

def consistent(events, expected):
    """Return True only if the ten events are internally consistent with expected.

    This says nothing about OS isolation or unlogged network activity.
    Extra keys in expected and in detail dicts are ignored. Event keys are exact.
    """
    hex_chars = '0123456789abcdef'
    model_chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_'

    # Validate the expected values before comparing anything against them.
    if type(expected) is not dict:
        return False
    hex_lengths = {
        'commit': 40, 'prompt_hash': 64, 'planning': 64, 'reply': 64,
        'approval': 64, 'proposal': 64, 'binary': 64, 'system': 64,
        'response_hash': 64, 'output': 64, 'revision': 40,
    }
    for key, length in hex_lengths.items():
        value = expected.get(key)
        if type(value) is not str or len(value) != length:
            return False
        if not all(char in hex_chars for char in value):
            return False
    model = expected.get('model')
    if type(model) is not str or not 1 <= len(model) <= 80:
        return False
    if not all(char in model_chars for char in model):
        return False

    # Exactly these events, once each, in this order.
    actions = (
        'baseline', 'plan-issued', 'claim-plan', 'outbound-plan', 'plan-received',
        'proposal-issued', 'claim-proposal', 'outbound-proposal', 'submit', 'review',
    )
    if type(events) is not list or len(events) != len(actions):
        return False
    details = []
    for event, action in zip(events, actions):
        if type(event) is not dict or set(event) != {'action', 'detail'}:
            return False
        if type(event['action']) is not str or event['action'] != action:
            return False
        if type(event['detail']) is not dict:
            return False
        details.append(event['detail'])

    # account has no expected value: take it from outbound-plan, check its format,
    # and require the same one in outbound-proposal.
    account = details[3].get('account')
    if type(account) is not str or len(account) != 64:
        return False
    if not all(char in hex_chars for char in account):
        return False

    planning = expected['planning']
    approval = expected['approval']
    proposal = expected['proposal']
    outbound = {
        'model': model, 'account': account, 'binary': expected['binary'],
        'system': expected['system'], 'isolation': 'supervised-native',
    }
    # Required detail values, in the same order as actions.
    required = (
        {'commit': expected['commit'], 'prompt_hash': expected['prompt_hash']},
        {'packet': planning, 'verified': False, 'replies': 2},
        {'route': model, 'packet': planning, 'approval': planning, 'retries': 0},
        dict(outbound, prompt=planning),
        {'reply': expected['reply'], 'approval': approval},
        {'approval': approval, 'packet': proposal},
        {'route': model, 'packet': proposal, 'approval': approval, 'retries': 0},
        dict(outbound, prompt=proposal),
        {'response_hash': expected['response_hash']},
        {'output': expected['output'], 'revision': expected['revision']},
    )
    # The exact type match rejects missing values, bools as ints and ints as bools.
    return all(
        type(detail.get(key)) is type(value) and detail[key] == value
        for detail, wanted in zip(details, required)
        for key, value in wanted.items()
    )
