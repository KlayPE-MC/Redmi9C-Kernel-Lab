#!/usr/bin/env python3
"""R3 latency policy on top of the verified R1 + R2 series."""
import argparse
from pathlib import Path
from apply_r1 import replace, commit, DEFCONFIG


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('--check-fixtures', action='store_true')
    args = parser.parse_args()
    root = args.source.resolve()
    def change(file, old, new):
        replace(root, file, old, new)
    def save(title, *files):
        commit(root, title, list(files), args.check_fixtures)

    sched = 'kernel/sched/cpufreq_schedutil.c'
    change(sched, '\t/* Interactive headroom; leave policy and PPM ceilings intact. */\n'
           '\tif (util >= max / 2 && util < max)\n'
           '\t\tfreq = min(freq + (freq >> 3), policy->max);',
           '\t/* Continuous headroom avoids abrupt changes at the R1 threshold. */\n'
           '\tfreq = min(freq + (freq >> 2), policy->max);')
    change(sched, '\ttunables->down_rate_limit_us = cpufreq_policy_transition_delay_us(policy);',
           '\t/* Respect driver transition latency; hold bursts across short stalls. */\n'
           '\ttunables->down_rate_limit_us = max_t(unsigned int, 8000,\n'
           '\t\tcpufreq_policy_transition_delay_us(policy));')
    save('schedutil: continuous headroom and asymmetric burst hysteresis', sched)

    ged = 'drivers/gpu/mediatek/ged/src/ged_dvfs.c'
    change(ged, '\t\t} else if (ui32GPULoading_avg >=\n'
           '\t\t\tloading_ud_table[ui32GPUFreq].up) {',
           '\t\t} else if (ui32GPULoading >= 80) {\n'
           '\t\t\t/* Respond to a new frame burst before the average catches up. */\n'
           '\t\t\ti32NewFreqID -= 2;\n'
           '\t\t} else if (ui32GPULoading_avg >=\n'
           '\t\t\tloading_ud_table[ui32GPUFreq].up) {')
    # Keep the same final index clamp, commit path, PPM and thermal limit callback.
    change(ged, '\tged_log_buf_print(ghLogBuf_DVFS,\n'
           '\t\t"[GED_K] timer: loading %u", ui32GPULoading);',
           '\tif (ged_log_perf_trace_enable)\n'
           '\t\tged_log_buf_print(ghLogBuf_DVFS,\n'
           '\t\t\t"[GED_K] timer: loading %u", ui32GPULoading);')
    save('ged: accelerate fallback frame bursts and gate per-sample logging', ged)

    swap = 'mm/swap.c'
    change(swap, '\tif (megs < 16)\n\t\tpage_cluster = 2;\n\telse\n\t\tpage_cluster = 3;',
           '\tif (megs <= 2048)\n\t\tpage_cluster = 1;\n\telse\n\t\tpage_cluster = 3;')
    scan = 'mm/vmscan.c'
    change(scan, 'int vm_swappiness = 60;',
           '/* Prefer retaining reusable file cache on this compressed-swap target. */\nint vm_swappiness = 100;')
    dirty = 'mm/page-writeback.c'
    change(dirty, 'int dirty_background_ratio = 10;', 'int dirty_background_ratio = 5;')
    change(dirty, 'int vm_dirty_ratio = 20;', 'int vm_dirty_ratio = 15;')
    save('mm: reduce swap-in amplification and dirty writeback bursts', swap, scan, dirty)

    block = 'block/mq-deadline.c'
    change(block, 'static const int read_expire = HZ / 4;', 'static const int read_expire = HZ / 8;')
    change(block, 'static const int fifo_batch = 8;', 'static const int fifo_batch = 4;')
    save('block: shorten mixed-load read service latency', block)

    change(DEFCONFIG, 'CONFIG_LOCALVERSION="-KlayPE-angelica-perf-r2-bakasu"',
           'CONFIG_LOCALVERSION="-KlayPE-angelica-perf-r3-extreme"')
    save('arm64: identify R3 Extreme, retaining R2 BakaSU and LTO', DEFCONFIG)


if __name__ == '__main__':
    main()
