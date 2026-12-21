#!/usr/bin/env python3
"""Apply independently reversible Angelica performance changes to pinned Niigo.

Every replacement checks the expected source text exactly once. Run against
the pinned upstream commit, never a dirty/arbitrary kernel source tree.
"""

import argparse
import subprocess
from pathlib import Path

BASE = "52de439978b96dbbd4e7b7d97ad9aef0c1822918"
DEFCONFIG = "arch/arm64/configs/blossom_defconfig"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def replace(root, name, old, new):
    path = root / name
    original = path.read_text(encoding="utf-8")
    if original.count(old) != 1:
        raise RuntimeError(f"{name}: expected exactly one match for {old!r}")
    path.write_text(original.replace(old, new, 1), encoding="utf-8", newline="\n")
    print(f"Changed {name}", flush=True)


def commit(root, title, paths, dry_run):
    if not dry_run:
        subprocess.run(["git", "-C", str(root), "diff", "--check"], check=True)
        subprocess.run(["git", "-C", str(root), "add", "--", *paths], check=True)
        subprocess.run(["git", "-C", str(root), "commit", "-m", title], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--check-fixtures", action="store_true", help="local exact-source fixture validation only")
    args = parser.parse_args()
    root = args.source.resolve()
    if not args.check_fixtures:
        if git(root, "rev-parse", "HEAD") != BASE or git(root, "status", "--porcelain"):
            raise RuntimeError("Expected clean pinned Niigo source")

    # Android 14 LMKD reads PSI, vmstat and cgroup accounting. MGLRU is
    # already present in this source; do not introduce a competing in-kernel
    # low-memory killer. Keep the reclaim instrumentation needed by userspace.
    replace(root, DEFCONFIG, "# CONFIG_VM_EVENT_COUNTERS is not set\n", "CONFIG_VM_EVENT_COUNTERS=y\n")
    replace(root, DEFCONFIG, "CONFIG_LRU_GEN_ENABLED=y\n", "CONFIG_LRU_GEN_ENABLED=y\nCONFIG_PSI=y\nCONFIG_MEMCG=y\nCONFIG_MEMCG_SWAP=y\nCONFIG_MEMCG_SWAP_ENABLED=y\n")
    replace(root, DEFCONFIG, "CONFIG_ZRAM_WRITEBACK=y\n", "CONFIG_ZRAM_WRITEBACK=y\nCONFIG_CRYPTO_LZ4=y\n")
    zram = "drivers/block/zram/zram_drv.c"
    replace(root, zram, 'static const char *default_compressor = "lzo";', 'static const char *default_compressor = "lz4";')
    commit(root, "mm: retain Android reclaim accounting and use LZ4 by default", [DEFCONFIG, zram], args.check_fixtures)

    # A faster ramp at moderate/high utilization without altering MediaTek OPPs,
    # regulator settings, PPM requests, or the kernel's policy maximum.
    sched = "kernel/sched/cpufreq_schedutil.c"
    replace(root, sched,
            "\tfreq = map_util_freq_with_margin(util, freq, max);\n#else",
            "\tfreq = map_util_freq_with_margin(util, freq, max);\n"
            "\t/* Interactive headroom; leave policy and PPM ceilings intact. */\n"
            "\tif (util >= max / 2 && util < max)\n"
            "\t\tfreq = min(freq + (freq >> 3), policy->max);\n#else")
    replace(root, DEFCONFIG, "CONFIG_CPU_FREQ_GOV_CONSERVATIVE=y\n", "CONFIG_CPU_FREQ_GOV_CONSERVATIVE=y\nCONFIG_CPU_FREQ_GOV_PERFORMANCE=y\n")
    commit(root, "schedutil: increase MTK busy-load headroom within policy limits", [sched, DEFCONFIG], args.check_fixtures)

    # Adapt the timer-mode part of Blossom Universal patch 0006 only. No
    # hard-coded GPU clock floor, no overclock/overvoltage, no limit bypass.
    ged = "drivers/gpu/mediatek/ged/src/ged_dvfs.c"
    replace(root, ged,
            "\t\telse if (ui32GPULoading >= 85)\n\t\t\ti32NewFreqID -= 2;\n"
            "\t\telse if (ui32GPULoading <= 30)\n\t\t\ti32NewFreqID += 2;\n"
            "\t\telse if (ui32GPULoading >= 70)\n\t\t\ti32NewFreqID -= 1;\n"
            "\t\telse if (ui32GPULoading <= 50)\n\t\t\ti32NewFreqID += 1;",
            "\t\telse if (ui32GPULoading >= 70)\n\t\t\ti32NewFreqID -= 2;\n"
            "\t\telse if (ui32GPULoading <= 20)\n\t\t\ti32NewFreqID += 2;\n"
            "\t\telse if (ui32GPULoading >= 45)\n\t\t\ti32NewFreqID -= 1;\n"
            "\t\telse if (ui32GPULoading <= 35)\n\t\t\ti32NewFreqID += 1;")
    commit(root, "ged: accelerate permitted GPU OPP selection in timer mode", [ged], args.check_fixtures)

    # eMMC read-latency bias under concurrent writes. Write anti-starvation
    # and write expiration are unchanged; shorter batches are the trade-off.
    block = "block/mq-deadline.c"
    replace(root, block, "static const int read_expire = HZ / 2;", "static const int read_expire = HZ / 4;")
    replace(root, block, "static const int fifo_batch = 16;", "static const int fifo_batch = 8;")
    replace(root, DEFCONFIG, "CONFIG_BLK_WBT=y\n", "CONFIG_MQ_IOSCHED_DEADLINE=y\nCONFIG_BLK_WBT=y\n")
    commit(root, "block: bias mq-deadline toward short interactive reads", [block, DEFCONFIG], args.check_fixtures)

    # The base already enables compiler LTO. Preserve it; Polly's fork-specific
    # flags are not a supported contract with the pinned stock AOSP compiler.
    # Debug INFO creates build/storage overhead, not a runtime speed claim.
    replace(root, DEFCONFIG, 'CONFIG_LOCALVERSION="-niigo-yoka_@jonjeexe"', 'CONFIG_LOCALVERSION="-KlayPE-angelica-perf-r1"')
    replace(root, DEFCONFIG, "CONFIG_LLVM_POLLY=y\n", "# CONFIG_LLVM_POLLY is not set\n")
    replace(root, DEFCONFIG, "CONFIG_DEBUG_INFO=y\n", "# CONFIG_DEBUG_INFO is not set\n")
    commit(root, "arm64: identify optimized R1 and use reproducible AOSP LTO build", [DEFCONFIG], args.check_fixtures)

    print("R1 series complete", flush=True)


if __name__ == "__main__":
    main()
