"""Negative controls for offline onboarding. No provider credentials or endpoints used."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import onboard as o


class ModelChecks(unittest.TestCase):
    def setUp(self):
        self.p = o.resolve('deepseek','deepseek-flash')
        self.marker = 'E1-' + 'a'*24
        self.req = self.p.build(self.marker)
        self.frames = list(o.fixture(self.req, 'allowed', 'a', 'b'))

    def test_catalog_runs_without_network(self):
        with patch('socket.socket', side_effect=AssertionError('Network access')):
            results = [o.qualify(o.resolve('deepseek',m)) for m in o.FAMILIES['deepseek'][1]]
        self.assertEqual(len({x['profile'] for x in results}),2)
        for result in results:
            self.assertFalse(result['live_enabled'])
            self.assertEqual(len(result['cases']),10)
            self.assertEqual([m for m,s in result['cases'].items() if s=='completed'],['allowed','fresh'])

    def test_prohibit_unreviewed_profiles(self):
        for changed in (replace(self.p,endpoint='http://external.invalid'),
                        replace(self.p,protocol='unexpected'),replace(self.p,model='other')):
            self.assertNotEqual(changed.identity(),self.p.identity())
            with self.assertRaises(RuntimeError):
                changed.build(self.marker)
        for marker in ('','raw prompt', self.marker+'\n'):
            with self.assertRaises(RuntimeError):
                self.p.build(marker)

    def test_normal_format_independent_example(self):
        rows = [
            b'data: {"object":"chat.completion.chunk","id":"1","model":"deepseek-flash","choices":[{"index":0,"delta":{"content":"Hi"},"finish_reason":null}]}\n\n',
            b'data: {"object":"chat.completion.chunk","id":"1","model":"deepseek-flash","choices":[{"index":0,"delta":{"content":""},"finish_reason":"stop"}],"usage":{}}\n\n',
            b'data: [DONE]\n\n']
        self.assertEqual(o.parse(self.p,rows),'Hi')

    def test_reject_ambiguous_or_partial_streams(self):
        for bad in ([],self.frames[:-1],self.frames+ self.frames[-1:],
                    self.frames[:2]+self.frames[-1:],self.frames[-2:],
                    self.frames[:4]+self.frames[1:], [b'x'*262145]):
            with self.assertRaises(RuntimeError):
                o.parse(self.p,bad)

    def test_mixed_or_forged_chunk(self):
        for old,new in ((b'"id":',b'"id":"fake","id":'),(b'"id":"',b'"id":"other-'),
                        (b'"index":0',b'"index":false'),(b'"content":',b'"tool_calls":'),
                        (b'"model":',b'"error":{},"model":'),(b'deepseek-flash',b'deepseek-v4-pro')):
            frames = self.frames[:]
            frames[1] = frames[1].replace(old,new)
            self.assertNotEqual(self.frames,frames)
            with self.assertRaises(RuntimeError):
                o.parse(self.p,frames)


if __name__=='__main__':
    unittest.main()
