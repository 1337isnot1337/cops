"""On-demand Codex Code Mode recipe. Shell output stays data."""
import json

HELPER = r'async a=>{const r=await tools.exec_command(a),{output,...m}=r;text(typeof output=="string"?JSON.stringify(m)+"\n"+output:r)}'
SETUP = 'store("x",' + json.dumps(HELPER) + ');'
GUIDE = (f'For repeated full shell results with unused slot x, register once using {SETUP} '
         'Then await eval(load("x"))(ARGS) with the original shell argument object. '
         'Unclipped replies give one metadata JSON line then exact output.')
