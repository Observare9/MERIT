"""Text-only response framing. Runs in the restricted relay."""
import json

def frame(kind, **data):
    return ('event: ' + kind + '\ndata: ' + json.dumps(dict(type=kind, **data)) + '\n\n').encode()


def chunks(name, first, last=None, *, model=None):
    if name == 'agy':
        item = dict(index=0, content=dict(role='model', parts=[dict(text=last or first)]))
        if last:
            item['finishReason'] = 'STOP'
        return ('data: ' + json.dumps(dict(candidates=[item])) + '\n\n').encode()
    if name == 'claude':
        if last is None:
            msg = dict(id='msg_lab', type='message', role='assistant', model=model or 'claude-sonnet-4-6',
                       content=[], stop_reason=None, stop_sequence=None, usage=dict(input_tokens=3, output_tokens=0))
            return (frame('message_start', message=msg) +
                    frame('content_block_start', index=0, content_block=dict(type='text', text='')) +
                    frame('content_block_delta', index=0, delta=dict(type='text_delta', text=first)))
        return (frame('content_block_delta', index=0, delta=dict(type='text_delta', text=last)) +
                frame('content_block_stop', index=0) +
                frame('message_delta', delta=dict(stop_reason='end_turn', stop_sequence=None),
                      usage=dict(output_tokens=4)) + frame('message_stop'))
    ref = dict(item_id='msg_lab', output_index=0, content_index=0)
    item = dict(id='msg_lab', type='message', role='assistant', content=[], status='in_progress')
    response = dict(id='resp_lab', object='response', model=model or 'gpt-5.4', status='in_progress', output=[])
    part = dict(type='output_text', text='', annotations=[])
    if last is None:
        return (frame('response.created', response=response) +
                frame('response.output_item.added', item=item, output_index=0) +
                frame('response.content_part.added', part=part, **ref) +
                frame('response.output_text.delta', delta=first, **ref))
    part.update(text=first + last)
    item.update(content=[part], status='completed')
    response.update(status='completed', output=[item])
    return (frame('response.output_text.delta', delta=last, **ref) +
            frame('response.output_text.done', text=first + last, **ref) +
            frame('response.content_part.done', part=part, **ref) +
            frame('response.output_item.done', item=item, output_index=0) +
            frame('response.completed', response=response))
