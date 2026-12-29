"""Synthetic peer threads. No network, stored chats or model responses."""
import unittest
from thread_check import thread_check


ASK = [1, 'A', 'B', 'ASK', 0]
AUTO = [2, 'C', 'peers', 'RESULT', 0]
NESTED = [ASK, [2, 'B', 'A', 'DELEGATE', 1], [3, 'A', 'B', 'ASK', 2],
          [4, 'B', 'C', 'DELEGATE', 3], [5, 'C', 'B', 'RESULT', 4],
          [6, 'B', 'A', 'ANSWER', 3], [7, 'A', 'B', 'RESULT', 2],
          [8, 'B', 'A', 'ANSWER', 1], [9, 'A', 'user', 'FINAL', 0]]


class ThreadChecks(unittest.TestCase):
    def check(self, rows, auto=False, expected=None):
        before = repr((rows, auto))
        got = thread_check(rows, auto)
        self.assertEqual(repr((rows, auto)), before)
        self.assertEqual(got, expected, before)
        self.assertEqual(repr(got), repr(expected), before)  # True != 1 in this contract

    def test_open_prefixes_and_nested_closures(self):
        for n in range(10):
            waiting = tuple(range(1, 1+min(n, max(0, 8-n))))
            links = tuple((9-i, i) for i in range(5, min(n, 8)+1))
            self.check(NESTED[:n], False, ('candidate' if n == 9 else 'open', waiting, links))
        for n, who in [(0, 'A'), (1, 'B'), (2, 'A'), (3, 'B')]:
            stopped = NESTED[:n]+[[n+1, who, 'user', 'PASS', n]]
            self.check(stopped, False, ('unresolved', tuple(range(1, n+1)), ()))
            self.check(stopped+[NESTED[n]])
        self.check(NESTED+[[10, 'A', 'B', 'ASK', 0]])
        self.check([[1, 'A', 'user', 'FINAL', 0]])
        self.check(NESTED[:6]+[[7, 'A', 'user', 'FINAL', 2]])
        self.check(NESTED[:6]+[[7, 'A', 'user', 'PASS', 2]], False,
                   ('unresolved', (1, 2), ((4, 5), (3, 6))))

    def test_automatic_result_never_answers_question(self):
        seq = [ASK, AUTO, [3, 'B', 'A', 'ANSWER', 1], [4, 'A', 'user', 'FINAL', 0]]
        self.check([], True, ('open', (), ()))
        for count in [1, 2]:
            self.check(seq[:count], True, ('open', (1,), ()))
        self.check(seq, True, ('candidate', (), ((1, 3),)))
        self.check(seq[:2]+[[3, 'B', 'user', 'PASS', 1]], True, ('unresolved', (1,), ()))
        self.check(seq, False)
        self.check(NESTED[:2], True)
        self.check(seq[:2]+[[3, 'A', 'user', 'FINAL', 0]], True)
        self.check(seq[:2]+[[3, 'C', 'peers', 'RESULT', 0]], True)
        self.check(seq[:2]+[[3, 'B', 'C', 'DELEGATE', 1]], True)
        peer = [[1, 'A', 'B', 'DELEGATE', 0], [2, 'B', 'A', 'RESULT', 1]]
        self.check(peer, True, ('open', (), ((1, 2),)))
        self.check(peer[:1]+[AUTO], True)
        self.check(peer+[[3, 'A', 'B', 'ASK', 0], [4, 'B', 'A', 'ANSWER', 3]],
                   True, ('open', (), ((1, 2), (3, 4))))

    def test_single_worker_and_length_bound(self):
        worker = [[1, 'A', 'C', 'DELEGATE', 0], [2, 'C', 'A', 'RESULT', 1]]
        self.check(worker, False, ('open', (), ((1, 2),)))
        self.check(worker[:1], True)
        self.check(worker+[[3, 'A', 'C', 'DELEGATE', 0]])
        self.check(worker[:1]+[[2, 'C', 'user', 'PASS', 1]])
        self.check(worker[:1]+[[2, 'C', 'B', 'ASK', 1]])
        self.check([[1, 'A', 'C', 'ASK', 0]])
        rows = [[i, 'BA'[i%2], 'AB'[i%2], 'ASK', i-1] for i in range(1, 14)]
        self.check(rows[:12], False, ('open', tuple(range(1, 13)), ()))
        self.check(rows)

    def test_mutations(self):
        for i, original in enumerate(NESTED):
            for col, bad in enumerate([0, 'user', original[1], 'ask', 99]):
                copy = NESTED[:]
                copy[i] = original[:]
                copy[i][col] = bad
                self.check(copy)
        self.check(NESTED[:3]+[[4, 'B', 'A', 'ANSWER', 1]])  # same peers, wrong question
        self.check(NESTED[:4]+[[5, 'C', 'A', 'RESULT', 4]])
        self.check([ASK, [2, 'B', 'A', 'RESULT', 1]])
        self.check([[1, 'A', 'B', 'DELEGATE', 0], [2, 'B', 'A', 'ANSWER', 1]])
        for bad in [None, 0, 1, 'true', 'False', 1.0, [], {}]:
            self.check([], bad)
        for bad in [None, True, 0, {}, 'ASK', (), (ASK,)]:
            self.check(bad)
        for bad in [None, False, {}, 1, 'ASK', tuple(ASK), [], ASK[:-1], ASK+[0]]:
            self.check([bad])
        for row in [ASK, AUTO]:
            for i, v in enumerate(row):
                for bad in [None, True, False, [], {}, float(v) if type(v) is int else v+' ']:
                    changed = row[:i]+[bad]+row[i+1:]
                    self.check(([ASK] if row is AUTO else [])+[changed], True)


if __name__ == '__main__':
    unittest.main()
