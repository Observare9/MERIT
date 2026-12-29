"""Decode one direct-model response in a credential-free, pipe-only Windows child."""
import hashlib
import json
import sys


def require(ok):
    if not ok:
        raise ValueError('Unconfirmed text reply.')


def unique(items):
    obj = dict(items)
    require(len(obj)==len(items))
    return obj


def decode(kind, model, raw):
    obj=json.loads(raw.decode('utf8'),object_pairs_hook=unique)
    require(type(obj) is dict and not obj.get('error'))
    if kind=='local':
        msg=obj['message']
        require(obj['model']==model and obj['done'] is True and obj['done_reason']=='stop'
                and msg['role']=='assistant' and set(msg)<= {'role','content','thinking'}
                and not any(obj.get(k) for k in ('remote_host','remote_model','remoteHost','remoteModel')))
        text=msg['content']
        result=dict(model=model,done=True,done_reason='stop',message=dict(role='assistant',content=text))
        for key in ('prompt_eval_count','eval_count'):
            if key in obj:
                require(type(obj[key]) is int and 0<=obj[key]<2**53)
                result[key]=obj[key]
    else:
        require(kind=='gemini' and obj['modelVersion']==model and type(obj['candidates']) is list)
        item,=obj['candidates']
        require(item['finishReason']=='STOP' and item.get('index',0)==0
                and item['content']['role']=='model' and not obj.get('promptFeedback',{}).get('blockReason'))
        parts=item['content']['parts']
        require(type(parts) is list and parts and all(set(p)=={'text'} and type(p['text']) is str for p in parts))
        text='\n'.join(p['text'] for p in parts)
        usage={}
        for key in ('promptTokenCount','candidatesTokenCount','thoughtsTokenCount'):
            if key in obj.get('usageMetadata',{}):
                value=obj['usageMetadata'][key]
                require(type(value) is int and 0<=value<2**53)
                usage[key]=value
        result=dict(modelVersion=model,candidates=[dict(finishReason='STOP',content=dict(
                    role='model',parts=[dict(text=text)]))],usageMetadata=usage)
    require(type(text) is str and text.strip() and len(text)<=65536)
    return result


def sample(kind,model,answer):
    if kind=='local':
        return dict(model=model,done=True,done_reason='stop',message=dict(role='assistant',content=answer))
    return dict(modelVersion=model,candidates=[dict(finishReason='STOP',
                content=dict(role='model',parts=[dict(text=answer)]))])


def worker():
    kind,model,prompt=json.loads(sys.stdin.buffer.readline(200000))
    require(kind in ('local','gemini') and type(prompt) is str and 0<len(prompt)<=12000)
    print(hashlib.sha256(prompt.encode()).hexdigest(),flush=True)
    raw=sys.stdin.buffer.read(1000001)
    require(0<len(raw)<=1000000)
    print(json.dumps(decode(kind,model,raw),ensure_ascii=True),flush=True)


def exchange(kind,model,prompt,provider_call,check,*,development=False):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import nullcontext
    from pathlib import Path
    import shutil
    import consult
    import native_windows as win
    require(win.current()==development and not win.c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin())
    evidence={}
    with win.container(development) as (identity,code,work,_,python,env):
        source=Path(__file__).resolve()
        staged=code/source.name
        shutil.copyfile(source,staged)
        require(win.digest(staged)==win.digest(source))
        def observe(pid):
            return nullcontext() if development else win.watch(pid,evidence=evidence)
        with ThreadPoolExecutor(4) as pool, win.start(
                [python,'-I','-B','-S',staged],work,env,identity,observe,
                inherit_restricted=development) as proc:
            err=pool.submit(win.read_bounded,proc.stderr,8192)
            data=json.dumps([kind,model,prompt],ensure_ascii=True).encode()+b'\n'
            require(pool.submit(proc.stdin.write,data).result(5)==len(data))
            require(pool.submit(proc.stdout.readline,68).result(8).rstrip(b'\r\n')==
                    hashlib.sha256(prompt.encode()).hexdigest().encode())
            check()
            parsed=[]
            def parse(raw):
                require(submitted and not parsed and 0<len(raw)<=1000000)
                check()
                output=pool.submit(win.read_bounded,proc.stdout,900000)
                require(pool.submit(proc.stdin.write,raw).result(10)==len(raw))
                proc.stdin.close()
                require(proc.wait(12000)==0 and not err.result(3))
                obj=json.loads(output.result(3),object_pairs_hook=unique)
                text=(obj['message']['content'] if kind=='local'
                      else obj['candidates'][0]['content']['parts'][0]['text'])
                require(type(text) is str and 0<len(text)<=65536 and text.strip())
                parsed.append(text)
                return obj
            submitted=False
            def authorize(body):
                nonlocal submitted
                require(not submitted)
                if kind=='local':
                    require(set(body)<={'model','messages','options','stream','think','keep_alive'}
                            and body['stream'] is False
                            and body['messages']==[{'role':'user','content':prompt}])
                else:
                    require(set(body)=={'contents','generationConfig'}
                            and body['contents']==[{'role':'user','parts':[{'text':prompt}]}])
                check()
                submitted=True
            binding=consult._isolated_reply.set((kind,model,check,parse,authorize))
            try:
                result=provider_call()
            finally:
                consult._isolated_reply.reset(binding)
            require(parsed==[result[2]] and not result[3].get('truncated') and result[3]['model']==model)
            check()
    if not development:
        require(evidence.get('samples',0)>0 and evidence['peak']==[0]*4)
    return (*result[:3],dict(result[3],network_observation=dict(
            pipe_only=True,client_samples=evidence.get('samples',0))))


if __name__=='__main__':
    worker()
