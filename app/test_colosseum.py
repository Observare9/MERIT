import unittest
import colosseum as lab
from colosseum import Trial


class Trials(unittest.TestCase):
    def test_exclusions_cannot_disappear(self):
        keys=dict.fromkeys("abcd",True)
        perfect=dict.fromkeys(keys,Trial(True,"saved",100,10))
        partial={k:Trial(True,"saved" if k in "ab" else "quarantined",100,10) for k in keys}
        scores=lab.score(keys,dict(single=partial,other=perfect))
        x,y=scores.values()
        self.assertEqual((x["paired_correct"],y["paired_correct"]),(2,2))
        self.assertEqual((x["correct"],y["correct"]),(2,4))
        self.assertEqual(x["exclusions"],{"quarantined":2})
        self.assertEqual(x["micros_per_accepted"],20)

    def test_missing_measurements(self):
        keys=dict.fromkeys("abcd",True)
        calls={k:Trial(True,status,None if k=="b" else 30,None if k=="b" else 5)
               for k,status in zip(keys,["saved","uncertain","incomplete","quarantined"])}
        x=lab.score(keys,dict(single=calls))["single"]
        self.assertEqual((x["missing_cost"],x["missing_ms"],x["mean_ms"]),(1,1,30))
        self.assertIsNone(x["micros_per_accepted"])
        self.assertIsNone(x["total_micros"])
        self.assertEqual(sum(x["exclusions"].values())+x["eligible"],4)

    def test_regression_and_correction_are_separate(self):
        keys=dict.fromkeys("abc",True)
        def trial(x):
            return Trial(x,"saved",0,0)
        x=lab.score(keys,dict(single=dict(a=trial(True),b=trial(False),c=trial(True)),
                              other=dict(a=trial(False),b=trial(True))))["other"]
        self.assertEqual((x["corrected"],x["regressed"],x["paired"]),(1,1,2))
        self.assertEqual(x["exclusions"],{"missing":1})
        self.assertIsNone(x["micros_per_accepted"])
        self.assertIsNone(x["total_micros"])

    def test_blinding_and_disagreement_only(self):
        self.assertEqual(lab.demo(),lab.demo())
        self.assertNotEqual(lab.blind(23)[0],lab.blind(24)[0])
        self.assertTrue(lab.decide([True]*3,lambda _:self.fail()))
        self.assertFalse(lab.decide([True,True,False],lambda _:False))
        self.assertIsNone(lab.decide([True,0,True]))
        with self.assertRaises(ValueError):
            lab.score({"a":True},dict(single={"a":Trial(True,"saved",True,10)}))
