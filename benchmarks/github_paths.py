"""Measure decoded response bytes for three GitHub PR file reads via gh.

The live reads need an authenticated gh. Exclude request bytes, transport
compression, headers and the two PR metadata reads used to detect drift.
Only publish aggregate counts, revision IDs and a digest of the path list.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cops
from cops_github_reads import PR_COUNT_QUERY, PR_PATHS_QUERY


def api(*args):
    data = subprocess.check_output(['gh', 'api', *args], timeout=60, stderr=subprocess.PIPE).rstrip(b'\n')
    return json.loads(data), len(data)


def measure(repo, number):
    endpoint = f'repos/{repo}/pulls/{number}'
    owner, name = repo.split('/')

    def revision():
        pr, _ = api(endpoint)
        return pr['base']['sha'], pr['head']['sha'], pr['changed_files']

    def query(document, *fields):
        doc, size = api('graphql', '-f', 'query=' + document, '-f', 'owner=' + owner,
                        '-f', 'repo=' + name, '-F', f'number={number}', *fields)
        return doc['data']['repository']['pullRequest'], size

    start = revision()
    if start[2] > 3000:
        raise ValueError('cannot compare every path above the REST file limit')
    rows, rest = [], 0
    for page in range(1, max(1, (start[2] + 99) // 100) + 1):
        changes, size = api(f'{endpoint}/files?per_page=100&page={page}')
        rest += size
        rows.extend(changes)

    paths, projected, cursor = [], 0, []
    for _ in range(30):
        result, size = query(PR_PATHS_QUERY, *cursor)
        projected += size
        paths.extend(node['path'] for node in result['files']['nodes'])
        info = result['files']['pageInfo']
        if not info['hasNextPage']:
            break
        cursor = ['-f', 'endCursor=' + info['endCursor']]
    else:
        raise ValueError('GitHub returned more than 30 pages')

    count, scalar = query(PR_COUNT_QUERY)
    if (start != revision() or start[2] != count['changedFiles'] or len(paths) != start[2]
            or paths != [item['filename'] for item in rows]):
        raise ValueError(f'{repo}#{number} changed or results differ')
    return dict(repo=repo, pr=number, base=start[0], head=start[1], files=len(paths),
                renamed=sum(item['status'] == 'renamed' for item in rows),
                paths_sha256=sha256('\0'.join(paths).encode()).hexdigest(),
                rest_bytes=rest, paths_bytes=projected, count_bytes=scalar)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', required=True, action='store_true', help='query the public pull requests')
    parser.parse_args()
    cases = [('1337isnot1337/cops', n) for n in (1, 2, 3)] + [('theskumar/python-dotenv', 154)]
    print(json.dumps([measure(*case) for case in cases], indent=2))
