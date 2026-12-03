"""Score model inputs and generated call fields after checking delivered results."""
import json
import re

import tiktoken

ENC = tiktoken.get_encoding('o200k_base')
UUID = re.compile(r'(?:at|msg)_[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def tokens(value):
    text = json.dumps(value, separators=(',', ':'), ensure_ascii=False)
    return len(ENC.encode_ordinary(text))


def message_inputs(req, stable=False):
    fields = {k: req[k] for k in ('input', 'tools', 'instructions', 'system', 'messages') if k in req}
    if stable and 'input' in fields:
        # Client-generated message IDs can vary with the random per-session UUID.
        fields['input'] = [
            {**item, 'id': 'id'} if UUID.fullmatch(item.get('id', '')) else item
            for item in fields['input']
        ]
    return fields


def prior_call(client, action, call, result):
    if client == 'codex':
        assert call['type'] == 'custom_tool_call' and call['call_id'] == result['call_id']
        blocks = result['output']
        assert blocks[0]['text'].startswith('Script completed') and len(blocks) == 2
        value = blocks[1]['text']
        if action == 'shell':
            data = json.loads(value)
            assert data['exit_code'] == 0 and data['output'] == '/work\n'
        elif action == 'lookup':
            assert [x['name'] for x in json.loads(value)] == ['mcp__c__t']
        else:
            assert value.rstrip('\n') == '/work'
        return {k: call[k] for k in ('namespace', 'name', 'input')}
    block = call['content'][0]
    reply = result['content'][0]
    assert block['id'] == reply['tool_use_id'] and not reply.get('is_error')
    content = reply['content']
    if action == 'lookup':
        assert content == [{'type': 'tool_reference', 'tool_name': 'mcp__c__t'}]
    else:
        text = content if isinstance(content, str) else content[0]['text']
        assert text.split('\n')[0] == '/work'
    return {k: block[k] for k in ('name', 'input')}


def measure(client, actions, requests):
    assert actions[-1] == 'done' and len(requests) == len(actions)
    rows = []
    for index, req in enumerate(requests):
        history = req.get('input', req.get('messages'))
        generated = 0
        if index:
            generated = tokens(prior_call(client, actions[index-1], *history[-2:]))
        rows.append([tokens(message_inputs(req)), tokens(message_inputs(req, stable=True)), generated])
    return rows
