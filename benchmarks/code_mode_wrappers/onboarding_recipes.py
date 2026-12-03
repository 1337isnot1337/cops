"""Frozen 7936c22 shell guide reference and the opt-in compact onboarding control."""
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


def guide_and_setup(mode, version):
    """Only these source literals are registered in the isolated client."""
    helper = HELPER if mode == 'frame' else POSITIONAL_HELPER
    if version == 'original':
        return (GUIDE, SETUP) if mode == 'frame' else (POSITIONAL_GUIDE, 'store("x",' + json.dumps(helper) + ');')
    setup = 'store("x",String(' + helper + '));'
    legend = ('Unclipped: JSON metadata (exit_code/session_id) LF exact output.' if mode == 'frame' else
              'Unclipped: [chunk_id,wall_time_seconds,exit_code,original_token_count] LF exact output. '
              '[[...]] substitutes session_id for exit_code. Object keeps names.')
    return 'Once if x unused: ' + setup + '\nThen await eval(load("x"))(ARGS) with original shell args. ' + legend, setup


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('frame', 'positional'))
    parser.add_argument('--original', action='store_true')
    args = parser.parse_args()
    print(guide_and_setup(args.mode, 'original' if args.original else 'compact')[0])
