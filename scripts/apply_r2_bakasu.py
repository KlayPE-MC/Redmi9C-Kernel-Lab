#!/usr/bin/env python3
"""Add the upstream BakaSU built-in manual hooks to the already patched R1.

The hook sites are adapted to Niigo's __do_execve_file lifetime (including
file-backed exec and both exits). No concealment, SuSFS or extra root providers.
"""
import argparse
import subprocess
from pathlib import Path

from apply_r1 import DEFCONFIG, commit, replace

BAKASU_SHA = "fa2d5e6d9b12ad1afea5e3c36463aca3ef6b42cd"


def remove_legacy_selinux(root):
    name = "security/selinux/hooks.c"
    # R1 never activated these old CONFIG_KSU exceptions. Do not turn them on
    # incidentally when adding the current root driver's own standard policy.
    replace(root, name,
            "#ifdef CONFIG_KSU\n\tstatic u32 ksu_sid;\n\tchar *secdata;\n\tint error;\n\tu32 seclen;\n#endif\n\n", "")
    replace(root, name,
            '#ifdef CONFIG_KSU\n\tif(!ksu_sid){\n\t\tsecurity_secctx_to_secid("u:r:su:s0", strlen("u:r:su:s0"), &ksu_sid);\n\t}\n'
            '\terror = security_secid_to_secctx(old_tsec->sid, &secdata, &seclen);\n\tif (!error) {\n'
            '\t\trc = strcmp("u:r:init:s0",secdata);\n\t\tsecurity_release_secctx(secdata, seclen);\n'
            '\t\tif(rc == 0 && new_tsec->sid == ksu_sid){\n\t\t\treturn 0;\n\t\t}\n\t}\n#endif\n\n', "")
    return name


def integrate(root, fixtures):
    if not fixtures:
        actual = subprocess.check_output(["git", "-C", str(root / "KernelSU"), "rev-parse", "HEAD"], text=True).strip()
        if actual != BAKASU_SHA:
            raise RuntimeError("BakaSU checkout does not match pinned revision")
        # Audit latent CONFIG_KSU code before the new symbol is enabled.
        audit = subprocess.run(["git", "-C", str(root), "grep", "-n", "-w", "CONFIG_KSU", "--", "*.c", "*.h"], capture_output=True, text=True)
        if audit.returncode not in (0, 1):
            raise RuntimeError("Failed to audit latent CONFIG_KSU references")
        print(audit.stdout, flush=True)
        unexpected = [line for line in audit.stdout.splitlines() if not line.startswith("security/selinux/hooks.c:")]
        if unexpected:
            raise RuntimeError("Unexpected pre-existing KSU code; audit before enabling it: " + "\n".join(unexpected))

    legacy = remove_legacy_selinux(root)
    commit(root, "selinux: keep R1 behavior rather than activate legacy KSU exception", [legacy], fixtures)

    exec_c = "fs/exec.c"
    declaration = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr,\n"
        "                              void *argv, void *envp, int *flags);\n"
        "extern int ksu_handle_post_execveat(int *fd, struct filename **filename_ptr,\n"
        "                                   void *argv, void *envp, int *flags, int *retval);\n"
        "#endif\n\n"
    )
    replace(root, exec_c, "static int __do_execve_file(int fd, struct filename *filename,\n", declaration + "static int __do_execve_file(int fd, struct filename *filename,\n")
    replace(root, exec_c,
            "\tstruct files_struct *displaced;\n\tint retval;\n\n\tif (IS_ERR(filename))\n\t\treturn PTR_ERR(filename);\n",
            "\tstruct files_struct *displaced;\n\tint retval;\n"
            "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tbool ksu_hooked = false;\n#endif\n\n"
            "\tif (IS_ERR(filename))\n\t\treturn PTR_ERR(filename);\n"
            "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
            "\t/* File-backed exec has no filename. Its lifetime is distinct. */\n"
            "\tif (filename && !file) {\n"
            "\t\tksu_hooked = true;\n"
            "\t\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n"
            "\t}\n#endif\n")
    post = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\t/* The post hook needs the live filename, before putname(). */\n"
        "\tif (ksu_hooked && filename && !IS_ERR(filename))\n"
        "\t\tksu_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval);\n"
        "#endif\n"
    )
    replace(root, exec_c,
            "\tfree_bprm(bprm);\n\tkfree(pathbuf);\n\tif (filename)\n\t\tputname(filename);\n\tif (displaced)\n\t\tput_files_struct(displaced);\n",
            "\tfree_bprm(bprm);\n\tkfree(pathbuf);\n" + post + "\tif (filename)\n\t\tputname(filename);\n\tif (displaced)\n\t\tput_files_struct(displaced);\n")
    replace(root, exec_c, "out_ret:\n\tif (filename)\n\t\tputname(filename);\n\treturn retval;\n", "out_ret:\n" + post + "\tif (filename)\n\t\tputname(filename);\n\treturn retval;\n")

    stat_c = "fs/stat.c"
    stat_decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_stat(int *dfd, const char __user **filename_user, int *flags);\n"
        "extern void ksu_handle_newfstat_ret(unsigned int *fd, struct stat __user **statbuf_ptr);\n"
        "#if defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_COMPAT_STAT64)\n"
        "extern void ksu_handle_fstat64_ret(unsigned long *fd, struct stat64 __user **statbuf_ptr);\n"
        "#endif\n#endif\n\n"
    )
    replace(root, stat_c, "#if !defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_SYS_NEWFSTATAT)\nSYSCALL_DEFINE4(newfstatat,", stat_decl + "#if !defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_SYS_NEWFSTATAT)\nSYSCALL_DEFINE4(newfstatat,")
    for macro, stype in (("newfstatat", "stat"), ("fstatat64", "stat64")):
        head = f"SYSCALL_DEFINE4({macro}, int, dfd, const char __user *, filename,\n\t\tstruct {stype} __user *, statbuf, int, flag)\n{{\n\tstruct kstat stat;\n\tint error;\n\n"
        replace(root, stat_c, head + "\terror = vfs_fstatat(dfd, filename, &stat, flag);", head + "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_stat(&dfd, &filename, &flag);\n#endif\n\terror = vfs_fstatat(dfd, filename, &stat, flag);")
    for macro, fdtype, stype, cp, hook in (("newfstat", "unsigned int", "stat", "cp_new_stat", "ksu_handle_newfstat_ret"), ("fstat64", "unsigned long", "stat64", "cp_new_stat64", "ksu_handle_fstat64_ret")):
        head = f"SYSCALL_DEFINE2({macro}, {fdtype}, fd, struct {stype} __user *, statbuf)\n{{\n\tstruct kstat stat;\n\tint error = vfs_fstat(fd, &stat);\n\n\tif (!error)\n\t\terror = {cp}(&stat, statbuf);\n"
        replace(root, stat_c, head + "\n\treturn error;\n}", head + f"\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tif (!error)\n\t\t{hook}(&fd, &statbuf);\n#endif\n\treturn error;\n}}")

    open_c = "fs/open.c"
    signature = "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)\n{\n"
    replace(root, open_c, signature + "\treturn do_faccessat(dfd, filename, mode);",
            "#ifdef CONFIG_KSU_MANUAL_HOOK\nextern int ksu_handle_faccessat(int *dfd, const char __user **filename_user, int *mode, int *flags);\n#endif\n\n" + signature +
            "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n#endif\n\treturn do_faccessat(dfd, filename, mode);")

    reboot_c = "kernel/reboot.c"
    signature = "SYSCALL_DEFINE4(reboot, int, magic1, int, magic2, unsigned int, cmd,\n\t\tvoid __user *, arg)\n"
    replace(root, reboot_c, signature, "#ifdef CONFIG_KSU_MANUAL_HOOK\nextern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd, void __user **arg);\n#endif\n\n" + signature)
    replace(root, reboot_c, "\tint ret = 0;\n\n\t/* We only trust the superuser with rebooting the system. */",
            "\tint ret = 0;\n\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n#endif\n\t/* We only trust the superuser with rebooting the system. */")
    commit(root, "android: integrate BakaSU documented 4.19 manual hooks", [exec_c, stat_c, open_c, reboot_c], fixtures)

    # Use BakaSU's supported LSM hooks on this 4.19 tree for setuid/initrc and
    # standard input_handler integration. Preserve the user's per-app policy.
    replace(root, DEFCONFIG, 'CONFIG_LOCALVERSION="-KlayPE-angelica-perf-r1"', 'CONFIG_LOCALVERSION="-KlayPE-angelica-perf-r2-bakasu"')
    replace(root, DEFCONFIG, "CONFIG_KALLSYMS_ALL=y\n", "CONFIG_KALLSYMS_ALL=y\n"
            "CONFIG_KSU=y\nCONFIG_KSU_MANUAL_HOOK=y\n"
            "CONFIG_KSU_MANUAL_HOOK_AUTO_SETUID_HOOK=y\n"
            "CONFIG_KSU_MANUAL_HOOK_AUTO_INITRC_HOOK=y\n"
            "CONFIG_KSU_MANUAL_HOOK_AUTO_INPUT_HOOK=y\n"
            "# CONFIG_KSU_TRACEPOINT_HOOK is not set\n# CONFIG_KSU_SUSFS is not set\n"
            "# CONFIG_KSU_DEBUG is not set\n# CONFIG_KSU_MULTI_MANAGER_SUPPORT is not set\n"
            "# CONFIG_KSU_DISABLE_MANAGER is not set\n# CONFIG_KSU_DISABLE_POLICY is not set\n")
    replace(root, "drivers/Kconfig", 'source "drivers/energy_model/Kconfig"\nendmenu', 'source "drivers/energy_model/Kconfig"\n\nsource "drivers/kernelsu/Kconfig"\nendmenu')
    path = root / "drivers/Makefile"
    before = path.read_text(encoding="utf-8")
    if "kernelsu/" in before:
        raise RuntimeError("Unexpected existing KernelSU driver entry")
    path.write_text(before.rstrip("\n") + "\n\nobj-$(CONFIG_KSU) += kernelsu/\n", encoding="utf-8", newline="\n")
    paths = [DEFCONFIG, "drivers/Kconfig", "drivers/Makefile"]
    if not fixtures:
        (root / "drivers/kernelsu").symlink_to("../KernelSU/kernel", target_is_directory=True)
        paths.append("drivers/kernelsu")
    commit(root, "arm64: build pinned BakaSU into R2 without alternative hooks", paths, fixtures)
    print("R2 BakaSU source integration complete", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("--check-fixtures", action="store_true")
    args = p.parse_args()
    integrate(args.source.resolve(), args.check_fixtures)
