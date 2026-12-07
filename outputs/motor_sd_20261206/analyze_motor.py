"""Reproduce steady motor-speed plots from unmodified SD logs."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import os
import statistics
import sys

deps = Path(os.environ.get('TEMP', '.')) / 'codex_motor_plot_deps'
if deps.exists():
    sys.path.insert(0, str(deps))

parser = argparse.ArgumentParser()
parser.add_argument('--source', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--plots', action='store_true')
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)

def read(name):
    with (args.source / name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))

events = read('EVENTS.CSV')
rpm = read('RPM.CSV')
motion = read('MOTION.CSV')
config = next(e['detail'] for e in events if e['type'] == 'config')
counts_per_rev = int(config.split('countsPerRev=')[1].split()[0])
samples = [(int(r['sample_ms']), int(r['milli_rpm']) / 1000,
            int(r['tim2_counter_u32']), int(r['elapsed_ms'])) for r in rpm]
assert all(a[0] < b[0] for a, b in zip(samples, samples[1:])), 'Nonmonotonic samples'

# Replay only actual motor-control commands; malformed CLI input changes no state.
direction, duty, running = 'forward', 0, False
segments = []
segment_start = 0
for event in events:
    if event['type'] != 'command':
        continue
    cmd = event['detail'].split()
    previous = (direction, duty, running)
    if cmd == ['motor2-dir', 'forward']:
        direction = 'forward'
    elif cmd == ['motor2-dir', 'reverse']:
        direction = 'reverse'
    elif len(cmd) == 2 and cmd[0] == 'motor2-duty':
        duty = int(cmd[1])
    elif cmd == ['motor2-start']:
        running = True
    elif cmd in (['motor2-stop'], ['motor2-brake'], ['motor2-init']):
        running = False
    if previous != (direction, duty, running):
        time = int(event['ms'])
        if previous[2] and previous[1] > 0:
            segments.append((*previous[:2], segment_start, time))
        segment_start = time
if running:
    segments.append((direction, duty, segment_start, samples[-1][0]))

summary = []
selected = []
for direction in ('forward', 'reverse'):
    for duty in (40, 60, 80, 100):
        candidates = [s for s in segments if s[:2] == (direction, duty)]
        if not candidates:
            raise ValueError(f'Missing measured plateau: {direction} {duty}%')
        segment = max(candidates, key=lambda s: s[3] - s[2])
        _, _, start, end = segment
        # Same rule for every point: last 5 s, ending 0.2 s before next command,
        # and at least 5 s after this command to exclude startup/PWM ramps.
        hi = end - 200
        lo = hi - 5000
        if lo < start + 5000:
            raise ValueError(f'Plateau too short: {segment}')
        rows = [r for r in samples if lo < r[0] <= hi]
        if not rows or rows[-1][0] - rows[0][0] < 4900:
            raise ValueError(f'Insufficient window coverage: {segment}')
        if max(b[0] - a[0] for a, b in zip(rows, rows[1:])) > 50:
            raise ValueError(f'Gap in measurement window: {segment}')
        mean = sum(abs(r[1]) * r[3] for r in rows) / sum(r[3] for r in rows)
        bins = [statistics.mean(abs(r[1]) for r in rows
                                if lo + i*1000 < r[0] <= lo+(i+1)*1000)
                for i in range(5)]
        spread = statistics.stdev(bins)
        if mean == 0:
            raise ValueError(f'No rotation in selected window: {segment}; bins={bins}')
        drift_pct = 100 * (bins[-1] - bins[0]) / mean
        if 100 * (max(bins)-min(bins))/mean > 1:
            raise ValueError(f'Selected window still varies by more than 1%: {segment}')
        # Independent check: signed 32-bit modular encoder delta over the window.
        delta = ((rows[-1][2] - rows[0][2] + 2**31) % 2**32) - 2**31
        counter_rpm = abs(delta) * 60000 / (counts_per_rev * (rows[-1][0]-rows[0][0]))
        if abs(counter_rpm - mean) > .15:
            raise ValueError(f'RPM/counter mismatch: {direction} {duty}')
        item = dict(direction=direction, duty_pct=duty, command_start_ms=start,
                    next_command_ms=end, window_start_ms=lo, window_end_ms=hi,
                    samples=len(rows), mean_rpm=mean, one_second_sd_rpm=spread,
                    drift_pct=drift_pct, one_second_means_rpm=bins,
                    counter_rpm=counter_rpm)
        summary.append(item)
        selected.extend(dict(direction=direction, duty_pct=duty, sample_ms=r[0],
                             speed_rpm=abs(r[1]), signed_rpm=r[1]) for r in rows)

for name, data in [('steady_summary.csv', summary), ('selected_samples.csv', selected)]:
    with (args.output / name).open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)
metadata = dict(source=str(args.source), counts_per_rev=counts_per_rev,
                selection='Last 5 s, ending 0.2 s before next command; at least 5 s after command. Longest segment for each direction/duty.',
                speed='Magnitude of logged milli_rpm / 1000; duration-weighted mean.',
                spread='Sample standard deviation of five consecutive 1 s means; not confidence interval.',
                source_sha256={n: hashlib.sha256((args.source/n).read_bytes()).hexdigest()
                               for n in ('EVENTS.CSV', 'RPM.CSV', 'MOTION.CSV')},
                points=summary)
(args.output / 'analysis.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(summary, ensure_ascii=False, indent=2))

if args.plots:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 11,
                         'axes.spines.top': True, 'axes.spines.right': True, 'axes.titleweight': 'bold',
                         'pdf.fonttype': 42})
    ymax = max(s['mean_rpm'] for s in summary) * 1.18
    for direction, title, stem in [('forward', 'Előre forgásirány', 'motor_fordulatszam_elore'),
                                    ('reverse', 'Hátra forgásirány', 'motor_fordulatszam_hatra')]:
        points = [s for s in summary if s['direction'] == direction]
        fig, ax = plt.subplots(figsize=(6.8, 3.8), layout='constrained')
        x = [s['duty_pct'] for s in points]
        y = [s['mean_rpm'] for s in points]
        ax.errorbar(x, y, yerr=[s['one_second_sd_rpm'] for s in points],
                    fmt='o-', color='tab:orange', capsize=3, markersize=4, linewidth=1.8,
                    label='Beállt szakasz átlaga ± szórás')
        for xx, yy in zip(x, y):
            ax.annotate(f'{yy:.1f}'.replace('.', ','), (xx, yy),
                        xytext=(0, 10), textcoords='offset points', ha='center')
        ax.set(xlabel='Beállított PWM-kitöltés [%]',
               ylabel=r'Kimenő tengely fordulatszáma [$\mathrm{min}^{-1}$]',
               title=title, xlim=(30, 110), ylim=(0, ymax), xticks=[40, 60, 80, 100])
        ax.grid(axis='both', color='#d9d9d9', linewidth=.7, linestyle='--')
        ax.set_axisbelow(True)
        ax.legend(loc='upper left', frameon=True, fontsize=9)
        for extension in ('pdf', 'png'):
            fig.savefig(args.output / f'{stem}.{extension}', dpi=220)
        plt.close(fig)
    # Diagnostic view preserves all raw 20 ms samples and marks selected windows.
    fig, axes = plt.subplots(2, 1, figsize=(11, 6), layout='constrained')
    for ax, direction in zip(axes, ('forward', 'reverse')):
        points = [s for s in summary if s['direction'] == direction]
        left = min(s['command_start_ms'] for s in points)
        right = max(s['next_command_ms'] for s in points)
        raw = [r for r in samples if left <= r[0] <= right]
        ax.plot([r[0]/1000 for r in raw], [abs(r[1]) for r in raw], lw=.35, color='#336B87')
        for s in points:
            ax.axvspan(s['window_start_ms']/1000, s['window_end_ms']/1000, alpha=.2, color='green')
            ax.axvline(s['command_start_ms']/1000, lw=.5, color='gray')
            ax.text(s['window_start_ms']/1000, ymax*.9, f"{s['duty_pct']}%", fontsize=9)
        ax.set(title=direction, xlabel='Napló időbélyege [s]', ylabel='Fordulatszám [1/min]', ylim=(0,ymax))
    fig.savefig(args.output / 'selection_diagnostic.png', dpi=140)
    plt.close(fig)
