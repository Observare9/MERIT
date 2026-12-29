"""No model or network. Check conversation routing and interruption."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from dialogue import Dialogue
import dialogue_local as lab


def room(limit=8):
    return Dialogue('Plan pickup','planner-only','dispatcher-only',limit,
                    shared_tasks={'lookup':'Find the matching ticket.'})


def say(d, reply):
    return d.deliver(d.reserve(),reply)


class Routes(unittest.TestCase):
    def test_generation_uses_closed_action_list_and_rechecks_result(self):
        d=room()
        t=d.reserve()
        spec=('Local','mock','manifest','isolated')
        def ask(*args,**kw):
            lab.consult.ollama('POST','/api/chat',dict(model='mock',options={}))
            return ('test','test','{"kind":"FINAL","text":"invented answer"}',{'actual_model':'mock'})
        with patch.object(lab.consult,'ask',side_effect=ask), patch.object(lab.consult,'ollama') as send:
            with self.assertRaisesRegex(ValueError,'private local'):
                lab.local_turn(t,spec)
            send.assert_not_called()
            marker=lab.local_engine.port.set(40001)
            try:
                with self.assertRaisesRegex(ValueError,'Unexpected response fields'):
                    lab.local_turn(t,spec)
                fields=send.call_args.args[2]['format']['properties']
                self.assertEqual(fields['kind']['enum'],list(t.actions))
                self.assertNotIn('FINAL',fields['kind']['enum'])
            finally:
                lab.local_engine.port.reset(marker)

    def test_relay_omits_other_brief_but_delivers_exact_words(self):
        d=room()
        first=d.reserve()
        self.assertNotIn('dispatcher-only',first.prompt)
        d.deliver(first,'ASK: Which pickup time works?')
        second=d.reserve()
        self.assertNotIn('planner-only',second.prompt)
        self.assertIn('Which pickup time works?',second.prompt)
        d.deliver(second,'ASK: Which warehouse?')
        answer=d.reserve()
        self.assertIn('Which warehouse?',answer.prompt)
        self.assertNotIn('dispatcher-only',answer.prompt)
        d.deliver(answer,'ANSWER: West')
        resume=d.reserve()
        self.assertIn('on message 1:',resume.prompt)
        self.assertIn('West',resume.prompt)

    def test_harness_checks_fact_source_and_wrong_selection(self):
        for response,final,ok in [('576280','Cedar 576280',True),('576280','Cedar 995675',False),
                                  ('576280','Your pickup ticket is 576280.',False),
                                  ('576280 or 995675','Cedar 576280',False)]:
            replies=iter(['ASK: ticket?', 'ASK: team?', 'ANSWER: Cedar',
                          'ANSWER: '+response,'FINAL: '+final])
            with patch('builtins.print'):
                if ok:
                    self.assertEqual(lab.trial('576280','995675','Cedar',lambda t:next(replies)),final)
                else:
                    with self.assertRaisesRegex(ValueError,'Incomplete reciprocal'):
                        lab.trial('576280','995675','Cedar',lambda t:next(replies))

    def test_reciprocal_clarification(self):
        d=room(5)
        for text in ('ASK: ticket?', 'ASK: which team?', 'ANSWER: Cedar',
                     'ANSWER: 214', 'FINAL: Cedar 214'):
            say(d,text)
        self.assertEqual([m.parent for m in d.messages],[0,1,2,1,0])
        self.assertEqual([m.speaker for m in d.messages],list('ABABA'))
        self.assertEqual(d.state,'candidate')
        self.assertEqual(d.messages[-1].recipient,'user')

    def test_requested_deliverables_reappear_at_final_step(self):
        d=Dialogue('Propose a fix','plan','verify',deliverables=('cause','reproduction steps'))
        say(d,'ASK: evidence?')
        t=d.reserve()
        self.assertNotIn('reproduction steps',t.prompt)
        d.deliver(t,'ANSWER: steps confirmed')
        self.assertIn('cause, reproduction steps',d.reserve().prompt)

    def test_clarification_arrives_only_after_question(self):
        d=Dialogue('Find pickup','plan','dispatch',clarification='Cedar')
        for text in ('ASK: ticket?', 'ASK: which team?'):
            t=d.reserve()
            self.assertNotIn('Cedar',t.prompt)
            d.deliver(t,text)
        t=d.reserve()
        self.assertIn('Cedar',t.prompt)
        d.deliver(t,'ANSWER: I need to check.')
        self.assertNotIn('Cedar',d.reserve().prompt)

    def test_task_reopens_after_clarification(self):
        d=room()
        say(d,'DELEGATE: lookup')
        say(d,'ASK: team?')
        say(d,'ANSWER: Cedar')
        t=d.reserve()
        self.assertEqual(t.speaker,'B')
        self.assertIn('finish task lookup',t.prompt)
        self.assertIn('Cedar',t.prompt)
        self.assertNotIn('planner-only',t.prompt)
        self.assertEqual(d.deliver(t,'RESULT: ticket 214').parent,1)
        t=d.reserve()
        self.assertNotIn('dispatcher-only',t.prompt)
        self.assertIn('ticket 214',t.prompt)
        self.assertNotIn('DELEGATE: one exact',t.prompt)
        d.deliver(t,'FINAL: Cedar 214')

    def test_peer_can_initiate_delegation(self):
        d=room()
        for text in ('ASK: which record?', 'DELEGATE: lookup', 'RESULT: 212',
                     'ANSWER: 212 is current','FINAL: use 212'):
            say(d,text)
        self.assertEqual(d.messages[1].recipient,'A')
        self.assertEqual(d.messages[3].parent,1)

    def test_cannot_send_to_outsider_or_invent_work(self):
        for text in ('SEND: C', 'DELEGATE: secrets', 'DELEGATE: lookup\nASK: new work',
                     'FINAL: all done','ANSWER: spoof', 'ASK: '+'x'*400, '', None):
            d=room()
            with self.assertRaises(ValueError):
                say(d,text)
            self.assertEqual(d.state,'unresolved')
            self.assertFalse(d.messages)

    def test_stop_invalidates_inflight_answer(self):
        d=room()
        say(d,'ASK: status?')
        t=d.reserve()
        d.stop()
        with self.assertRaises(ValueError):
            d.deliver(t,'ANSWER: late')
        self.assertEqual(len(d.messages),1)
        self.assertEqual(d.state,'stopped')

    def test_fake_sender_cross_room_and_replay(self):
        d=room()
        t=d.reserve()
        for fake in (replace(t,speaker='B'), replace(t,prompt='different'), room().reserve()):
            with self.assertRaises(ValueError):
                d.deliver(fake,'ASK: status?')
        d.deliver(t,'ASK: status?')
        with self.assertRaises(ValueError):
            d.deliver(t,'ASK: repeat?')
        self.assertEqual(d.calls,1)

    def test_only_one_reservation(self):
        d=room()
        def request(_):
            try:
                return d.reserve()
            except ValueError:
                return None
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(bool(x) for x in pool.map(request, range(32))),1)
        self.assertEqual(d.calls,1)

    def test_no_false_completion(self):
        for first,bad in [('ASK: task?', 'FINAL: done'),('DELEGATE: lookup','ANSWER: done'),
                          ('ASK: task?','RESULT: done')]:
            d=room()
            say(d,first)
            with self.assertRaises(ValueError):
                say(d,bad)
            self.assertEqual(d.state,'unresolved')

    def test_no_repeat_delegation(self):
        d=room()
        say(d,'DELEGATE: lookup')
        say(d,'RESULT: found')
        with self.assertRaises(ValueError):
            say(d,'DELEGATE: lookup')

    def test_budget_reserves_room_for_replies(self):
        for cap in range(3,13):
            d=room(cap)
            while d.state=='active':
                t=d.reserve()
                actions=t.prompt.rsplit('Allowed next messages',1)[1]
                d.deliver(t,f'ASK: detail {d.calls}?' if 'ASK:' in actions else
                          'ANSWER: detail' if 'ANSWER:' in actions else 'FINAL: response')
            self.assertLessEqual(d.calls,cap)
            self.assertEqual(d.state,'candidate')
        d=room(3)
        say(d,'ASK: fact?')
        with self.assertRaises(ValueError):
            say(d,'ASK: expand?')

    def test_pass_leaves_no_final(self):
        d=room()
        say(d,'DELEGATE: lookup')
        say(d,'PASS: missing ledger')
        self.assertEqual(d.state,'unresolved')
        with self.assertRaises(ValueError):
            d.reserve()


if __name__=='__main__':
    unittest.main()
