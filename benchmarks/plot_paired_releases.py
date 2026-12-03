"""Plot the matched ordinary-pytest studies from their published receipts."""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parent


def observed_pairs():
    wheel = json.loads((ROOT / 'wheel_ordinary/results.json').read_text())['attempts']
    packaging = json.loads((ROOT / 'packaging_ordinary/trial.json').read_text())['aggregate']['attempts']
    assert all(a['correct'] for a in wheel)
    assert all(a['verified_release'] and a['usage']['exact'] for a in packaging)
    studies = [
        ('wheel', {a['arm']: (a['totals']['total'], a['seconds']) for a in wheel}),
        ('packaging', {a['id']: (a['usage']['known']['total_tokens'], a['wall_seconds']) for a in packaging}),
    ]
    rows = []
    for project, attempts in studies:
        for pair in (1, 2):
            stock, cops = (attempts[f'{pair}-{arm}'] for arm in ('shell', 'cops'))
            rows.append((f'{project}   {pair}', [100 * (t/s - 1) for s, t in zip(stock, cops)]))
    return rows


if __name__ == '__main__':
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 11,
                         'svg.fonttype': 'none', 'svg.hashsalt': 'cops-release-comparison'})
    rows = observed_pairs()
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 3.2), sharey=True)
    fig.subplots_adjust(left=.18, right=.95, wspace=.15, top=.74, bottom=.19)
    fig.suptitle('Four matched pairs passed their release checks', x=.04, ha='left', size=17, weight='bold')
    for idx, (ax, title) in enumerate(zip(axes, ['Provider tokens per release', 'Elapsed time per release'])):
        ax.set_title(title, fontsize=12, loc='left', pad=12)
        ax.set_axisbelow(True)
        ax.axvline(0, color='#69737b', lw=1.2)
        for i, (name, values) in enumerate(rows):
            y = len(rows)-i-1
            value = values[idx]
            color = '#006a66' if value < 0 else '#934113'
            ax.barh(y, value, height=.24, color=color)
            ax.text(value+(.65 if value >= 0 else -.65), y, f'{value:+.1f}%',
                    ha='left' if value >= 0 else 'right', va='center', color=color, fontsize=10)
        ax.set_xlim(-20, 25)
        ax.set_ylim(-.55, 3.55)
        ax.set_xticks([-20, -10, 0, 10, 20])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f'{x:g}%'))
        ax.set_yticks([3,2,1,0], [r[0] for r in rows])
        ax.grid(axis='x', color='#e1e6e8', linewidth=.7)
        ax.tick_params(length=0)
        ax.spines[:].set_visible(False)
    fig.text(.04,.025,'Change from stock pytest. Negative values favor COPS. Each pair used two fresh agents.',size=10)
    dest = ROOT / 'packaging_ordinary/pairs.svg'
    fig.savefig(dest, metadata={'Date': None, 'Title': 'Paired changes in provider tokens and elapsed time'})
    plt.close(fig)
    svg = dest.read_text().replace('<svg ', '<svg role="img" aria-label="Paired changes in provider tokens and elapsed time" ', 1)
    dest.write_text('\n'.join(line.rstrip() for line in svg.splitlines()) + '\n')
