"""On-demand Codex Code Mode recipes. Shell output stays data."""
# The wire probe reads this fixed expression as data from a source checkout.
HELPER = r'async a=>{const r=await tools.exec_command(a),{output,...m}=r;text(typeof output=="string"?JSON.stringify(m)+"\n"+output:r)}'
POSITIONAL_HELPER = (
    'async a=>{const r=await tools.exec_command(a),{output,...m}=r'
    ',k=Object.keys(m),v=Object.values(m),h='
    'k.length==4&&k[0]=="chunk_id"&&k[1]=="wall_time_seconds"'
    '&&k[3]=="original_token_count"?(k[2]=="exit_code"?v:k[2]=="session_id"?[v]:m):m;'
    r'text(typeof output=="string"?JSON.stringify(h)+"\n"+output:r)}'
)


def _setup(helper):
    return 'store("x",String(' + helper + '));'


def _guide(setup, legend):
    return ('Once if x unused: ' + setup + '\nThen await eval(load("x"))(ARGS) with original shell args. '
            + legend)


SETUP = _setup(HELPER)
GUIDE = _guide(SETUP, 'Unclipped: JSON metadata (exit_code/session_id) LF exact output.')
POSITIONAL_GUIDE = _guide(
    _setup(POSITIONAL_HELPER),
    'Unclipped: [chunk_id,wall_time_seconds,exit_code,original_token_count] LF exact output. '
    '[[...]] substitutes session_id for exit_code. Object keeps names.',
)
