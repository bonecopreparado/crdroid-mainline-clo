<p align="center"><img src="https://raw.githubusercontent.com/bonecopreparado/crdroid-mainline-clo/perf/7.4-integration/docs/img/banner.svg" alt="crDroid with Linux 7.4 on the Galaxy S20 FE. Recovery boots, Android does not yet." width="100%"></p>

<p align="center"><a href="https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/README.md">Português</a> · <b>English</b></p>

# crDroid with Linux 7.4 on the Galaxy S20 FE

An **experimental, unofficial** port of crDroid 13.2, with Android 17, to the Snapdragon 865 Galaxy S20 FE (`r8q`). It replaces Samsung's 4.19 kernel with **Linux 7.4**, and uses open drivers where they exist.

> [!WARNING]
> **Android does not boot yet.** The whole ROM builds, and the recovery runs Linux 7.4 on a real phone, but the Samsung bootloader always starts recovery. There is no ROM to use. Status as of **January 2, 2027**.

The detailed guides are in Portuguese. This page covers the essentials.

## Where it stands

```mermaid
flowchart LR
    A["Samsung bootloader"] ==>|"always"| R["recovery<br/>Linux 7.4 boots"]
    A -.->|"never reached"| B["boot<br/>Linux 7.4"]
    B -.-> C["Android 17"]
    classDef ok fill:#ff5a1f,stroke:#ff5a1f,color:#190a0b
    classDef todo fill:none,stroke:#b98577,stroke-dasharray:4 4
    class A,R ok
    class B,C todo
```

| Step | Status |
| --- | --- |
| Pinned sources, 1,284 projects | ✅ |
| Full ROM build, `reference` profile | ✅ all offline checks pass |
| ZIP installation on an SM-G781B | ✅ finished without errors |
| Recovery with Linux 7.4 | ✅ display, touch, keys, USB, ADB, UFS, SD card and battery readings |
| **Android** | ⛔ **the bootloader never reaches the `boot` partition** |
| GPU, video, camera, audio, modem, Wi-Fi and sensors on the phone | ⚪ not tested |
| Performance on the phone | ⚪ not measured |

In a virtual machine, the control kernel passes 99 boot, 26 CPU and 14 memory checks with the ROM's own Clang.

## The open problem

On an SM-G781B that came straight from One UI, every restart ends in recovery. The Samsung logo shows **once**. If Android had started and crashed, it would show twice.

Already ruled out:

| Suspect | What we saw |
| --- | --- |
| Bad write to `boot` | the partition hash matches the image in the ZIP |
| `vbmeta` verification | disabled, flags are 3 |
| A recovery request in `misc` or the PMIC | both are empty |
| The way our kernel restarts | leaving Download Mode gives the same result |
| Our recovery alone | the tester reports the same with OrangeFox |
| A stuck Volume Up key | the kernel does not see it pressed |

Our `boot.img` uses header version 2, with the device tree inside. Before December 30, the original project started through U-Boot and GRUB. The next test is to flash that U-Boot and see if the bootloader runs it at all: [steps, in Portuguese](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/docs/ESTADO.md#próximo-passo-o-teste-do-u-boot).

**If you know how the SM8250 Samsung bootloader picks recovery, please [open an issue](https://github.com/bonecopreparado/crdroid-mainline-clo/issues).** The same goes if AOSP on your S20 FE kept returning to recovery and you found a way out.

## For mainline developers

Kernel patches are in [patches/kernel/mainline/sm8250](https://github.com/bonecopreparado/crdroid-mainline-clo/tree/perf/7.4-integration/patches/kernel/mainline/sm8250), on top of the [Vanadium tree](https://gitlab.com/vanadium-oss/sm8250/mainline/linux). These may be useful outside this phone:

| Patch | What it does |
| --- | --- |
| [0068](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/patches/kernel/mainline/sm8250/0068-rust-Inline-C-helpers-when-Clang-has-a-newer-LLVM-th.patch) | lets `RUST_INLINE_HELPERS` work when Clang has a newer LLVM than rustc |
| [0069](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/patches/kernel/mainline/sm8250/0069-arm64-dts-qcom-sm8250-samsung-Reserve-the-tail-of-th.patch) | reserves 4 MiB of hypervisor memory that became free RAM when the bootloader added its own node |
| [0009](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/patches/kernel/mainline/sm8250/0009-power-reset-qcom-pon-Drop-a-reboot-mode-once-it-has-.patch) | drops a reboot mode once it has been used |

The reason, test and way to undo each of the 140 patches are in [series.json](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/patches/series.json), in Portuguese. The patches have not been sent upstream.

## Models

| Model | Status |
| --- | --- |
| **SM-G781B** (5G) | recovery boots, Android does not |
| SM-G781N, SM-G7810 (5G) and SM-G780G (4G) | same target, untested |
| SM-G781U, V and W | not analyzed. Do not install |
| **SM-G780F** | ⛔ **not supported: it is Exynos** (`r8s`) |

## Check and build

Run the offline tests on Ubuntu 24.04:

```bash
sudo apt-get install device-tree-compiler lz4
```

```bash
git clone -b perf/7.4-integration https://github.com/bonecopreparado/crdroid-mainline-clo && cd crdroid-mainline-clo && python3 tests/run.py
```

Build only the kernel, with 8 GB of RAM and 10 GB of disk. This one is for testing patches, not for installing:

```bash
tools/get_toolchain.sh ~/r8q-llvm && R8Q_LLVM=~/r8q-llvm tools/build_kernel.sh ~/r8q-kernel
```

Build the whole ROM, with 64 GB of RAM and 400 GB free. The first command lists missing packages:

```bash
tools/doctor.sh ~/android-r8q rom
```

```bash
R8Q_PROFILE=reference tools/build_rom.sh ~/android-r8q
```

> [!CAUTION]
> Unlocking the bootloader wipes the phone and trips Knox for good. **Back up EFS first:** the IMEI and calibration are unique, and the stock firmware does not restore them. User data is **not encrypted** in this port. Builds use the public AOSP test key and include Samsung files without a redistribution license, so do not distribute them.

## Credits and license

Based on the work of [Vanadium](https://gitlab.com/vanadium-oss/sm8250), [samsung-sm8250-aosp-mainline](https://github.com/samsung-sm8250-aosp-mainline), [me-cafebabe-aosp-mainline](https://github.com/me-cafebabe-aosp-mainline), [LineageOS](https://github.com/LineageOS) and [crDroid](https://github.com/crdroidandroid). Optional groups include code from [CachyOS](https://github.com/CachyOS), [BORE](https://github.com/firelzrd/bore-scheduler) and Android, with authorship kept. Problems here are not theirs: please report them in this repository.

What was written here is [Apache-2.0](https://github.com/bonecopreparado/crdroid-mainline-clo/blob/perf/7.4-integration/LICENSE). Each patch follows the license of the project it changes, such as GPL-2.0 for the kernel. Not affiliated with Samsung, Google or crDroid. Much of the code and text was made with help from Claude.
