"""Read-only stdio MCP fixture. Only the fixed worktree-root lookup can run."""
import json
import subprocess
import sys


def dispatch(method, params):
    if method == 'initialize':
        return {'protocolVersion': params['protocolVersion'], 'capabilities': {'tools': {}},
                'serverInfo': {'name': 'c', 'version': '1'}}
    if method == 'tools/list':
        schema = {'type': 'object', 'properties': {'c': {'type': 'string'}}, 'required': ['c']}
        return {'tools': [{'name': 't', 'description': 'Run a COPS read.', 'inputSchema': schema,
                           'annotations': {'readOnlyHint': True}}]}
    if method == 'ping':
        return {}
    if method == 'tools/call' and params == {'name': 't', 'arguments': {'c': '33'}}:
        text = subprocess.check_output(['/trusted/33'], cwd='/work', text=True).rstrip('\n')
        with open('/work/mcp-calls', 'a') as receipt:
            print(text, file=receipt)
        return {'content': [{'type': 'text', 'text': text}]}
    raise ValueError('unsupported fixture method or arguments')


if __name__ == '__main__':
    for line in sys.stdin:
        request = json.loads(line)
        if 'id' not in request:
            continue
        response = {'jsonrpc': '2.0', 'id': request['id']}
        try:
            params = request.get('params', {}).copy()
            params.pop('_meta', None)
            response['result'] = dispatch(request['method'], params)
        except (KeyError, ValueError) as error:
            response['error'] = {'code': -32602, 'message': str(error)}
        print(json.dumps(response), flush=True)
