# Redmi 9C Kernel Lab — Angelica Performance R1

Android 14, Blossom OSS/R vendor, MT6765G. A reproducible kernel-only experiment based on [Niigo 4.19.325](https://github.com/jonjeexe/niigo_kernel_xiaomi_blossom/tree/52de439978b96dbbd4e7b7d97ad9aef0c1822918). The current Yaoyoro stock kernel is a different 4.19.127 binary; this build is not a claim of runtime compatibility. Tested hardware OPPs and thermal/PPM protections are not changed.

## Changes implemented

The workflow downloads the pinned source and `scripts/apply_r1.py` applies five exact-match, separate commits. The complete source diff and build configuration are attached to the run, so the experiment is auditable and reversible.

| Area | Files / change | Expected effect and trade-off |
|---|---|---|
| Memory | `arch/arm64/configs/blossom_defconfig`, `drivers/block/zram/zram_drv.c`: MEMCG, swap controller, PSI, VM events and default LZ4; preserve enabled MGLRU | Android LMKD can use accounting and pressure signals; more bookkeeping but avoids incompatible memory policy. LZ4 favors decompression latency. Existing vendor fstab can still configure backing storage. |
| CPU | `kernel/sched/cpufreq_schedutil.c:get_next_freq`: extra 12.5% headroom when MTK utilization is at least half capacity; policy max remains authoritative | Faster ramp in medium/heavy workloads, potentially more heat; no new OPPs. |
| GPU | `drivers/gpu/mediatek/ged/src/ged_dvfs.c:ged_dvfs_policy`: timer-mode thresholds 70/45 up, 20/35 down | Faster ramp and longer residency at permitted performance states. The commit path and `mt_gpufreq_get_thermal_limit_index()` stay intact. Other GPU modes unchanged. |
| I/O | `block/mq-deadline.c`: read expiry HZ/4, queue dispatch batch 8; deadline enabled | Bias against long competing writes; potential loss of throughput for large sequential transfers. |
| Build | LTO stays enabled, unsupported Polly disabled; debug information omitted, unique localversion | Reproducible toolchain, smaller build artifacts; no claim that removing DWARF alone speeds up execution. |

Reference studied: [Blossom Universal](https://github.com/plmzaq2112/blossom-4.19-universal/tree/4.19.325-universal/build-tools/patches), particularly patch 0006 (timer-mode GPU DVFS, adapted without forced clocks), 0018/0019 (memcg; this Niigo already declares `shrinker_rwsem`) and 0020 (proc visibility). The reference's overvoltage, forced GPU floors, DTB workarounds, simple LMK, enlarged memory watermarks and unsupported O3/Polly are not included. The G35 already exposed CPU 2301/1800 MHz and GPU 680 MHz in the real device; forcing reference voltage/frequency tables could reduce compatibility. Source patch distribution retains upstream GPL license terms.

## Build

Run the GitHub Actions workflow `Build Angelica R1`. It fetches pinned Niigo and Android R clang-r383902, builds `blossom_defconfig` plus R1, checks required config and emits `Image.gz`, configuration, checksums, source diff, logs and any compiled module/DTB artifacts. This repository deliberately contains no personal boot image or credentials.

## Magisk and installation constraint

No KernelSU, BakaSU, APatch or other kernel root implementation is added. **The artifact is the kernel payload, not an automatically flashable boot image.** Existing Magisk-patched boot is kept offline and will be used as the ramdisk/header reference when packaging. Do not overwrite recovery, vbmeta, LK, DTBO or vendor partitions. Vendor modules from the existing 4.19.127 kernel have a different vermagic and MODVERSIONS; Niigo uses built-in connectivity drivers. ABI, actual DTB and module loading require checking before a flashable artifact is handed over. Never disable signature/version checks to force mismatched modules.

The user explicitly requested compiling the first optimized revision, not an unmodified reference. Build success does not prove device boot or improved performance. If the experiment is later flashed and fails, restore the known-good **Magisk-patched boot** (not the unrooted original). Each source change is independently revertible in the CI-generated revision history; the upstream source stays untouched.
