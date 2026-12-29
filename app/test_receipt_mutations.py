"""Independent black-box cases for consistent(events, expected).

Only the unittest class imports the candidate. The case generators can be
inspected separately without loading or running any candidate code.
"""
from copy import deepcopy
import json
import unittest


def digest(index, length=64):
    # Distinct invented values, each with a leading zero and both letters and digits.
    return ('0a' + format(index, '02x') + 'bcdef123456789ab' * 4)[:length]


def fixture():
    x = dict(commit=digest(1, 40), prompt_hash=digest(2), planning=digest(3),
             reply=digest(4), approval=digest(5), proposal=digest(6),
             model='Claude.test_5-6', binary=digest(7), system=digest(8),
             response_hash=digest(9), output=digest(10), revision=digest(11, 40))
    account = digest(12)
    def event(action, **detail):
        return dict(action=action, detail=detail)
    return [
        event('baseline', commit=x['commit'], prompt_hash=x['prompt_hash']),
        event('plan-issued', packet=x['planning'], verified=False, replies=2),
        event('claim-plan', route=x['model'], packet=x['planning'], approval=x['planning'], retries=0),
        event('outbound-plan', model=x['model'], account=account, binary=x['binary'],
              prompt=x['planning'], system=x['system'], isolation='supervised-native'),
        event('plan-received', reply=x['reply'], approval=x['approval']),
        event('proposal-issued', approval=x['approval'], packet=x['proposal']),
        event('claim-proposal', route=x['model'], packet=x['proposal'], approval=x['approval'], retries=0),
        event('outbound-proposal', model=x['model'], account=account, binary=x['binary'],
              prompt=x['proposal'], system=x['system'], isolation='supervised-native'),
        event('submit', response_hash=x['response_hash']),
        event('review', output=x['output'], revision=x['revision']),
    ], x


def replace_all(field, replacement):
    """Keep all comparisons satisfied, so only format validation can reject a case."""
    events, expected = fixture()
    if field == 'account':
        old = events[3]['detail']['account']
    else:
        old = expected[field]
        expected[field] = replacement
    for event in events:
        for key, value in event['detail'].items():
            if value == old:
                event['detail'][key] = replacement
    return events, expected


def valid_cases():
    yield 'distinct baseline', *fixture()
    events, expected = fixture()
    for event in events:
        event['detail'].update(unrelated={'extra': [None, False, 'ignored']}, trace=0)
    yield 'unrelated detail fields', events, expected
    # The literal ASCII identifier 'null' is distinct from a JSON null.
    for model in ('null', 'x', 'A9.b-c_D', 'M' * 80):
        yield 'model ' + repr(model), *replace_all('model', model)
    for field in ('account', 'commit', 'revision', 'output'):
        size = 40 if field in ('commit', 'revision') else 64
        yield 'all zero ' + field, *replace_all(field, '0' * size)


def invalid_cases():
    events, expected = fixture()
    malformed = (None, True, False, 0, 1, 2.0, '', 'null', [], {}, [None], {'k': []})
    for value in malformed:
        yield 'bad events', value, expected
        yield 'bad expected', events, value
    yield 'events mapping', {str(i): e for i, e in enumerate(events)}, expected
    yield 'expected sequence', events, list(expected)
    for i, original in enumerate(events):
        action = original['action']
        yield 'delete ' + action, events[:i] + events[i+1:], expected
        yield 'duplicate ' + action, events[:i] + [deepcopy(original)] + events[i:], expected
        for j in range(i+1, len(events)):
            swapped = events.copy()
            swapped[i], swapped[j] = swapped[j], swapped[i]
            yield f'swap {i} and {j}', swapped, expected
        for j, other in enumerate(events):
            if i == j:
                continue
            duplicate = events.copy()
            duplicate[i] = deepcopy(other)
            yield f'replace {i} by {j}', duplicate, expected
        for value in malformed:
            broken = events.copy()
            broken[i] = value
            yield 'bad row ' + action, broken, expected
        for key in ('action', 'detail'):
            broken = deepcopy(events)
            del broken[i][key]
            yield f'missing {action}.{key}', broken, expected
            for value in malformed:
                if key == 'detail' and value == {} and len(original['detail']) == 1:
                    continue  # Covered by deleting its sole field below.
                broken = deepcopy(events)
                broken[i][key] = value
                yield f'bad {action}.{key}', broken, expected
        for changed in (action.upper(), action + ' ', 'approval', 'account', 'unknown'):
            broken = deepcopy(events)
            broken[i]['action'] = changed
            yield 'renamed ' + action, broken, expected
        broken = deepcopy(events)
        broken[i]['extra'] = None
        yield 'extra row key ' + action, broken, expected
        for key, original_value in original['detail'].items():
            broken = deepcopy(events)
            del broken[i]['detail'][key]
            yield f'missing {action}.{key}', broken, expected
            if type(original_value) is str:
                alternative = {'model': expected['model'].lower(), 'route': expected['model'].lower(),
                               'isolation': 'native'}.get(
                    key, digest(99, len(original_value)))
                changes = (*malformed, alternative)
            else:
                # Equal under ordinary Python comparison but invalid JSON types for these fields.
                changes = (*malformed, -1, 0.0, 3, '0', '2', 'false')
            for value in changes:
                if type(value) is type(original_value) and value == original_value:
                    continue
                broken = deepcopy(events)
                broken[i]['detail'][key] = value
                yield f'changed {action}.{key}', broken, expected
    for index in range(len(events)+1):
        for name in ('account', 'approval', 'extra'):
            added = dict(action=name, detail={})
            yield f'extra {name} at {index}', events[:index] + [added] + events[index:], expected
    for field, value in expected.items():
        missing = expected.copy()
        del missing[field]
        yield 'missing expected ' + field, events, missing
        different = 'Other' if field == 'model' else digest(99, len(value))
        yield 'mismatched expected ' + field, events, dict(expected, **{field: different})
    for field in (*expected, 'account'):
        if field == 'model':
            changes = ('a'*81, 'ñ', 'a b', 'a/b', 'a:b', 'a+', 'a\n', 'a\x00', 'a９')
        else:
            n = 40 if field in ('commit', 'revision') else 64
            changes = ('a'*(n-1), 'a'*(n+1), 'a'*(104-n), '0'*(n-1)+'\n',
                       '0'*n+'\n', *(char + 'a'*(n-1) for char in ('A', 'g', '１', '١', 'ａ', ' ', '-')))
        for value in (*malformed, *changes):
            if field == 'model' and value == 'null':
                value='null!'
            yield 'consistently malformed ' + field, *replace_all(field, value)


class ReceiptMutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from receipt_check import consistent
        cls.validate = staticmethod(consistent)

    def check_cases(self, cases, answer):
        for number, (label, events, expected) in enumerate(cases, 1):
            with self.subTest(case=number, mutation=label):
                args = deepcopy((events, expected))
                original = json.dumps(args)
                self.assertIs(self.validate(*args), answer)
                self.assertEqual(json.dumps(args), original, 'Input mutated')

    def test_valid(self):
        self.check_cases(valid_cases(), True)

    def test_invalid(self):
        self.check_cases(invalid_cases(), False)



class InterruptedReceipts(unittest.TestCase):
    def test_every_prefix_and_terminal(self):
        from receipt_state import describe
        actions = ['baseline','plan-issued','claim-plan','outbound-plan','plan-received',
                   'proposal-issued','claim-proposal','outbound-proposal','submit','review']
        labels = {2:'prepared',3:'plan-claimed',4:'plan-pending',5:'approval-needed',
                  7:'proposal-claimed',8:'proposal-pending',9:'rendering',10:'review'}
        terminal = {'revoke':'stopped','expired':'expired','deny':'blocked'}
        invalid = ('invalid',None,True)
        valid = {}
        for n,label in labels.items():
            head = tuple(actions[:n])
            attempts = int(n>=4) + int(n>=8)
            pending = n in (3,4,7,8)
            valid[head,n==10] = (label,attempts,pending)
            if n==10:
                continue
            for suffix,end in terminal.items():
                valid[head+(suffix,),False] = (end,attempts,pending)
                if pending or n==9:
                    cleanup='closed-plan' if n<5 else 'closed-proposal'
                    valid[head+(suffix,cleanup),False] = (end,attempts,pending)
        valid[tuple(actions[:4])+('context-request',),False] = ('needs-context',1,False)
        endings=['closed-plan','closed-proposal','context-request','bad',*terminal,*actions]
        for n in range(11):
            for tail in [(),*((a,) for a in endings),*((a,b) for a in endings for b in endings)]:
                seq = tuple(actions[:n])+tail
                for verified in (True,False):
                    self.assertEqual(describe(list(seq),verified),valid.get((seq,verified),invalid), (seq,verified))
        for bad in (1,0,{},[],None,'review',True,False):
            self.assertEqual(describe(bad,True),invalid)
            self.assertEqual(describe(actions[:4]+[bad],False),invalid)
            if type(bad) is not bool:
                self.assertEqual(describe(actions,bad),invalid)
        for i in range(9):
            swapped = actions.copy()
            swapped[i],swapped[i+1] = swapped[i+1],swapped[i]
            self.assertEqual(describe(swapped,True),invalid)

if __name__ == '__main__':
    unittest.main()
