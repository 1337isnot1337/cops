"""On-demand Codex Code Mode recipes. Shell output stays data."""
import json

# The wire probe reads this fixed expression as data from a source checkout.
HELPER = r'async a=>{const r=await tools.exec_command(a),{output,...m}=r;text(typeof output=="string"?JSON.stringify(m)+"\n"+output:r)}'
POSITIONAL_HELPER = (
    'async a=>{const r=await tools.exec_command(a),{output,...m}=r'
    ',k=Object.keys(m),v=Object.values(m),h='
    'k.length==4&&k[0]=="chunk_id"&&k[1]=="wall_time_seconds"'
    '&&k[3]=="original_token_count"?(k[2]=="exit_code"?v:k[2]=="session_id"?[v]:m):m;'
    r'text(typeof output=="string"?JSON.stringify(h)+"\n"+output:r)}'
)


def _guide(setup):
    return (f'For repeated full shell results with unused slot x, register once using {setup} '
            'Then await eval(load("x"))(ARGS) with the original shell argument object. '
            'Unclipped replies give one metadata JSON line then exact output.')


SETUP = 'store("x",' + json.dumps(HELPER) + ');'
GUIDE = _guide(SETUP)
POSITIONAL_GUIDE = (_guide('store("x",' + json.dumps(POSITIONAL_HELPER) + ');')
                    + ' Array header [chunk_id,wall_time_seconds,exit_code,original_token_count].'
                    ' Double brackets mean session_id replaces exit_code. Objects keep names.'
                    ' After first LF is output.')
