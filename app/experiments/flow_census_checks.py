"""Run python -I -B experiments/flow_census_checks.py. Synthetic records only."""
import itertools
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from win_trace import flow_census, reconcile

MAX = 2**63 - 1
LOSS = 2**31 - 1
A = [4, 1, 65535, 1, 1, 1, 5, 5, 3, 7]
B = [4, 1, 65535, 2, 5, 5, 5, 0, 7, 3]
C = [4, 1, 65535, 0, 0, 0, 0, MAX, 0, 0]
D = [4, 1, 65535, 3, MAX, 0, MAX, 1, 7, 3]


class FlowChecks(unittest.TestCase):
    def verify(self, rows, lost=0, expected=None):
        before = repr((rows, lost))
        result = flow_census(rows, lost)
        self.assertEqual(repr((rows, lost)), before)
        if expected is None:
            self.assertIsNone(result, before[:350])
        else:
            self.assertIs(type(result), tuple)
            self.assertTrue(all(type(n) is int for n in result))
            self.assertEqual(result, (*expected, lost), before[:350])

    def test_schema(self):
        for x in [None, True, False, 0.0, -1, LOSS+1, '1', {}, []]:
            self.verify([A, B], x)
        for x in [None, False, 0, {}, '', (), (A,), A]:
            self.verify(x)
        for x in [None, False, 0, {}, '', tuple(A), [], A[:-1], A+[0]]:
            self.verify([A, B, x])
        for i, n in enumerate(A):
            for x in [False, True, float(n), str(n), None, {}, [], -1, MAX+1]:
                self.verify([B, A[:i]+[x]+A[i+1:]])
        for i, x in [(0, 5), (1, 0), (2, 1), (2, 65536), (3, 4)]:
            self.verify([B, A[:i]+[x]+A[i+1:]])
        self.verify([[4, 5, 4, 3, 0, 0, 0, 0, 0, 0]])
        self.verify([C]*4097)
        self.verify([C]*4096, LOSS, (0, 0, 0, 1, 0, 0))
        self.verify([], 0, (0,)*6)

    def test_timing(self):
        for i in range(4, 10):
            self.verify([C[:i]+[0 if i == 7 else 1]+C[i+1:]])
            self.verify([D[:i]+[MAX+1]+D[i+1:]])
        for role in [1, 2]:
            for op, first, last, end in itertools.product(range(4), repeat=4):
                for tx, rx in [(0, 0), (MAX, 0), (0, MAX), (MAX, MAX)]:
                    valid = op > 0 and (not end or end > op)
                    if tx or rx:
                        valid &= op <= first <= last <= (end or MAX)
                    else:
                        valid &= first == last == 0
                    row = [6, 2, 3, role, op, first, last, end, tx, rx]
                    self.verify([row], 0, (0, 0, 1, 0, 0, 0) if valid else None)

    def test_pairing(self):
        # Equal boundary, reversed observations, and intervals without a known end.
        self.verify([B, A], LOSS, (1, 0, 0, 0, 0, 0))
        self.verify([A[:7]+[0, 3, 7], B[:4]+[MAX, MAX, MAX, 0, 7, 3]],
                    0, (1, 0, 0, 0, 0, 0))
        self.verify([A, B[:4]+[6, 6, 6, 0, 7, 4]], 0, (0, 0, 0, 0, 0, 1))
        for tx, rx in [(7, 4), (4, 3), (3, 7)]:
            self.verify([B[:8]+[tx, rx], A], 1, (0, 0, 0, 0, 1, 0))
        for rows in [[A, A], [B, B], [A, B, C], [C, C], [D, A], [B, D], [A, B]*2]:
            self.verify(rows, 0, (0, 0, 0, 1, 0, 0))
        # Two incorrect flows cancel in aggregate. Neither may pass.
        self.verify([A, B[:8]+[8, 3], [6]+A[1:], [6]+B[1:8]+[6, 3]],
                    0, (0, 0, 0, 0, 2, 0))

    def test_generated_groups(self):
        # Oracle by construction. Count the chosen labels BEFORE mixing all sides.
        rng = random.Random(347)
        for _ in range(250):
            counts, rows = [0]*6, []
            for i in range(rng.randrange(1, 42)):
                prefix = [4 if i%2 else 6, 1+i//4, 100+(i//2)%2]
                label = rng.randrange(6)
                counts[label] += 1
                start = rng.randint(1, 10000)
                x, y = rng.randrange(8), rng.randrange(8)
                role = rng.choice([1, 2])

                def side(r, t, tx, rx):
                    data = t if tx or rx else 0
                    return prefix+[r, t, data, data, t+1, tx, rx]

                a = side(role, start, x, y)
                b = side(3-role, start+(2 if label == 5 else 1), y, x+(label == 4))
                options = [[a, b], [prefix+C[3:]], [rng.choice([a, prefix+D[3:]])],
                           [a, b, a], [a, b], [a, b]]
                rows.extend(options[label])
            rng.shuffle(rows)
            self.verify(rows, rng.randrange(LOSS+1), counts)


class AttemptTests(unittest.TestCase):
    def test_missing_hidden_by_duplicate_and_conflicting_counters(self):
        a,b=[1,2,1,4,9],[1,2,2,4,9]
        self.assertEqual(reconcile([a,b],[a,a]),(0,1,0,1,0,0))
        self.assertEqual(reconcile([a,b,b],[a,[1,2,1,9,4]]),(0,0,0,2,0,0))
        self.assertEqual(reconcile([a,b],[b,[2,1,1,4,9]]),(1,1,1,0,0,0))
        self.assertEqual(reconcile([a,b],[b,[1,2,3,4,9]]),(1,1,1,0,0,0))

    def test_empty_direction_and_types(self):
        a=[1,2,1,0,0]
        self.assertEqual(reconcile([a,[1,2,2,1,0]],[a,[1,2,2,0,1]]),(0,0,0,0,1,1))
        self.assertEqual(reconcile([],[a]),(0,0,1,0,0,0))
        for wrong in [1,True,None,{},(),[None],[a[:-1]],[a+[1]],[tuple(a)],[[1,1,1,0,0]]]:
            self.assertIsNone(reconcile(wrong,[]))
            self.assertIsNone(reconcile([],wrong))
        for i in range(5):
            for v in [True,False,1.0,'1',None,{},[],MAX+1,-1]+([0,2**31] if i<3 else []):
                row=a.copy()
                row[i]=v
                self.assertIsNone(reconcile([a,row],[a]))
                self.assertIsNone(reconcile([a],[a,row]))

    def test_capacity(self):
        rows=[[2**31-1,1,k+1,MAX,MAX] for k in range(4096)]
        self.assertEqual(reconcile(rows,rows[::-1]),(4096,0,0,0,0,0))
        self.assertIsNone(reconcile(rows+[rows[0]],rows))
        self.assertIsNone(reconcile(rows,rows+[rows[0]]))

    def test_generated_ledger_pairs(self):
        rng=random.Random(909)
        for _ in range(1000):
            left,right=[],[]
            counts=[0]*6
            for attempt in range(1,rng.randrange(2,40)):
                target=[1,2,attempt]
                a=target+[2,7]
                b=target+[7,2]
                c=target+[0,0]
                label=rng.randrange(6)
                counts[label]+=1
                x,y=[([a],[a]),([a],[]),([],[a]),rng.choice([
                    ([a,b],[]),([a],[b,a]),([c,c,c],[a,b])]),
                    ([a],[b]),([c],[c])][label]
                left.extend(x)
                right.extend(y)
            rng.shuffle(left)
            rng.shuffle(right)
            before=repr((left,right))
            self.assertEqual(reconcile(left,right),tuple(counts))
            self.assertEqual(repr((left,right)),before)


if __name__ == '__main__':
    unittest.main()
