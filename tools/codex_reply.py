"""Pass stdin to a trusted command and emit its single Codex final answer.

Append this to the check command in checked_task.py --proposal
  --agent python /path/to/codex_reply.py codex exec --json --sandbox read-only -
The child inherits stdin and stderr. Cached input is included in input.
"""
import json
import subprocess
import sys


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def read_reply(stream):
    state = 'initial'
    answer = None
    commentary = False
    for line in stream:
        event = json.loads(line.decode('utf-8'), object_pairs_hook=unique)
        kind = event['type']
        if kind == 'thread.started' and state == 'initial':
            state = 'ready'
        elif kind == 'turn.started' and state in ('initial', 'ready'):
            state = 'active'
        elif kind in ('item.started', 'item.updated', 'item.completed'):
            item = event['item']
            name = item['type']
            # Codex can report a startup warning before the actual turn.
            if (state == 'ready' and kind == 'item.completed' and name == 'error'
                    and item.get('severity') == 'warning'):
                continue
            if state != 'active' or not isinstance(name, str) or name == 'error':
                raise ValueError
            if kind == 'item.completed' and name == 'agent_message':
                if answer is not None:
                    raise ValueError
                if item.get('phase') == 'commentary':
                    commentary = True
                    continue
                # Clients without phase labels must send just one message.
                if item.get('phase') != 'final_answer' and ('phase' in item or commentary):
                    raise ValueError
                answer = item['text']
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError
        elif kind == 'turn.completed' and state == 'active':
            if event.get('status', 'completed') != 'completed' or event.get('error') is not None:
                raise ValueError
            usage = event['usage']
            values = [usage[k] for k in ('input_tokens', 'cached_input_tokens', 'output_tokens')]
            incoming, cached, outgoing = values
            if (any(type(n) is not int or not 0 <= n < 2**63 for n in values)
                    or cached > incoming or incoming + outgoing == 0):
                raise ValueError
            print(f'tokens input={incoming} cached_input={cached} output={outgoing} gross={incoming + outgoing}',
                  file=sys.stderr)
            state = 'complete'
        else:
            raise ValueError
    if state != 'complete' or answer is None:
        raise ValueError
    return answer.encode('utf-8')


def main(command):
    if not command or command == ['--help']:
        print(__doc__, file=sys.stderr)
        return 0 if command else 2
    try:
        with subprocess.Popen(command, stdout=subprocess.PIPE) as child:
            answer = read_reply(child.stdout)
    except OSError:
        print('Cannot run the supplied command or read its output.', file=sys.stderr)
        return 2
    except (ValueError, TypeError, KeyError, RecursionError):
        print('Expected one successful Codex JSON turn with usage and one final answer.', file=sys.stderr)
        return 2
    if child.returncode:
        return child.returncode if 0 < child.returncode < 256 else 1
    sys.stdout.buffer.write(answer)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
