"""Opt-in two-context Qwen trial. Uses only generated toy facts, no live room."""
from pathlib import Path
import json
import secrets
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent)]
import consult
import local_engine
from dialogue import Dialogue
from p2_review import unique


def local_turn(turn,spec):
    """Constrain formatting at generation. The engine still checks every action."""
    schema = dict(type='object', required=['kind','text'], additionalProperties=False,
                  properties=dict(kind=dict(type='string',enum=list(turn.actions)),
                                  text=dict(type='string',minLength=1,maxLength=350)))
    original=consult.ollama
    def controlled(method,path,data=None):
        if path=='/api/chat':
            if method!='POST' or data['model']!=spec[1] or local_engine.port.get()==11434:
                raise ValueError('Expected the private local model')
            data=dict(data,format=schema,options=dict(data['options'],temperature=0,num_predict=180))
        return original(method,path,data)
    prompt=turn.prompt.replace('Use exactly one allowed prefix.',
        'Reply with a JSON object. Put the uppercase action in kind and only your natural message in text.')
    with patch.object(consult,'ollama',controlled):
        _,_,reply,meta=consult.ask('ollama:'+spec[1],spec,prompt,effort='off')
    if meta.get('actual_model')!=spec[1] or meta.get('truncated'):
        raise ValueError('Unexpected or incomplete model reply')
    data=json.loads(reply,object_pairs_hook=unique)
    if (type(data) is not dict or data.keys()!={'kind','text'} or
            data['kind'] not in turn.actions or type(data['text']) is not str):
        raise ValueError('Unexpected response fields')
    return data['kind']+': '+data['text']


def trial(code, alternative, team, ask):
    tickets = {team:code, ('Birch' if team=='Cedar' else 'Cedar'):alternative}
    room = Dialogue(
        'Return both the team name and its correct pickup ticket. The dispatcher must verify the team before releasing a ticket.',
        'You are the planner. Request the pickup ticket from dispatch. The team name will become available '
        'when dispatch asks for it. Then answer their question. When you receive the ticket, report both fields.',
        'You are dispatch. If the team is missing, ASK which team. '
        'Once they confirm it, answer with only the matching ticket. Never share the other ticket. '
        + 'Ticket list: ' + str(sorted(tickets.items())),limit=7,
        deliverables=('assigned team name','matching six-digit ticket number'),
        clarification='The assigned team is '+team+'.')
    while room.state=='active':
        turn = room.reserve()
        raw = ask(turn)
        try:
            msg = room.deliver(turn,raw)
        except ValueError:
            print('Rejected synthetic turn',room.calls,turn.speaker,ascii(raw)[:420],flush=True)
            raise
        print(msg.number,msg.speaker,'->',msg.recipient,msg.kind,'reply to',msg.parent,msg.text,flush=True)
    messages = room.messages
    if (room.state!='candidate' or len(messages)!=5
            or [m.kind for m in messages]!=['ASK','ASK','ANSWER','ANSWER','FINAL']
            or team.lower() in messages[0].text.lower()
            or team.lower() not in messages[2].text.lower()
            or any(code in m.text for m in messages[:3])
            or any(alternative in m.text for m in messages)
            or code not in messages[3].text or code not in messages[4].text
            or team.lower() not in messages[4].text.lower()):
        raise ValueError('Incomplete reciprocal exchange')
    return messages[-1].text


def main():
    name='qwen3.5:9b'
    spec=('Local', name, local_engine.installed()[name], 'isolated')
    codes=secrets.SystemRandom().sample(range(100000,1000000),4)
    try:
        for i,team in enumerate(('Cedar','Birch')):
            trial(str(codes[2*i]),str(codes[2*i+1]),team,lambda turn:local_turn(turn,spec))
        print('Two reciprocal exchanges complete. One local model in two roles. No independent network trace.')
    finally:
        local_engine.close()


if __name__=='__main__':
    if sys.argv[1:]!=['--local']:
        raise SystemExit('Use --local for the fixed offline trial.')
    main()
