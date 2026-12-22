# Redmi 9C Kernel Lab — Angelica Performance R1

## R3 Extreme (experimental)

R3 applies every R1 and R2 commit first. `scripts/apply_r3.py` then creates five separate, exact-match commits against the pinned source. The build publishes `r3-source.patch` and the full commit history. Hardware OPP tables, regulators, PPM, thermal callbacks, SELinux, BakaSU configuration and device-tree/partition layout are unchanged.

| Source | R3 policy | Trade-off |
|---|---|---|
| `kernel/sched/cpufreq_schedutil.c` | continuous 25% headroom within policy maximum; down-transition delay at least 8 ms, driver up-delay retained | faster burst response, higher active power |
| `drivers/gpu/mediatek/ged/src/ged_dvfs.c` | fallback reacts to instantaneous 80% load before smoothed utilization; two OPP steps, existing index/thermal clamps; per-sample log gated by existing trace flag | more GPU residency; fewer routine diagnostic lines |
| `mm/swap.c`, `mm/vmscan.c` | two-page maximum default swap readahead on <=2 GiB; swappiness 100 | less decompression/read amplification; can increase swap pressure |
| `mm/page-writeback.c` | background dirty threshold 5%, foreground 15% | shorter write bursts, potentially more frequent writeback |
| `block/mq-deadline.c` | read expiry HZ/8 and batch 4; write starvation/expiry unchanged | prioritizes reads; may reduce sequential throughput |

Defaults can be overridden by Android init or vendor policy. Validate the actual runtime governor, swap and I/O settings rather than inferring them from compilation. Compare three cold-process TikTok launches, PSI memory/I/O, swap-in/out, frame stats and CPU/GPU/battery temperatures to R2 at similar uptime. Stop the benchmark at 45°C battery temperature; leave all existing hardware-specific thermal protections intact. R3 has not been boot-tested. Retain the verified R2 boot for recovery; do not reuse the R1 Magisk ramdisk.

## R2 BakaSU branch

The `r2-bakasu` branch builds the **entire R1 series first**, then integrates [BakaSU](https://github.com/Baka-SU/BakaSU/tree/fa2d5e6d9b12ad1afea5e3c36463aca3ef6b42cd) at a pinned revision using its [official non-GKI manual hooks](https://bakasu.org/guide/manual-integrate). The original R1 branch and artifacts remain unchanged. BakaSU is built in (not LKM); no SuSFS, alternate manager support, debug mode or other kernel root provider is enabled. The root driver retains per-app permission profiles and manager verification.

The `__do_execve_file()` hook respects filename lifetime and excludes file-backed exec, and both success/error paths call the post hook before releasing the filename. Two dormant legacy `CONFIG_KSU` SELinux exception blocks from the Niigo base are removed to retain the R1 security behavior rather than activate them unintentionally. CPU/GPU DVFS, memory, I/O and LTO changes from R1 are retained without modification. The build logs explicitly check all required R1 options and the selected BakaSU configuration. When packaging R2, use the verified **clean unrooted R1 ramdisk**, not the Magisk-patched one; no additional Magisk or APatch should be installed. Device boot and BakaSU manager access are still unverified until testing.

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
