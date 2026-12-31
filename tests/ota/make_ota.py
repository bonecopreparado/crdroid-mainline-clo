#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Gera uma OTA completa com o código real do crDroid e o instalador real do r8q.

    tests/ota/make_ota.py "$ANDROID_WS" saida.zip

Do checkout usa build/make, device/samsung/r8q, vendor/lineage e
system/tools/mkbootimg.

As imagens são inventadas e pequenas. O que se testa é o script de instalação: a
ordem, as partições que ele toca e o que confere. Nada é instalado e o ZIP não é
assinado. Precisa de brotli, zip e protobuf 3.20 ("pip install protobuf==3.20.3").
"""

import os
import re
import struct
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fixtures  # noqa: E402

PAGE = 4096

# O programa do Soong copia o ZIP sem as entradas pedidas em -x.
ZIP2ZIP = """
import sys, zipfile
a = sys.argv[1:]
drop = {v for k, v in zip(a, a[1:]) if k == "-x"}
with zipfile.ZipFile(a[a.index("-i") + 1]) as i, zipfile.ZipFile(a[a.index("-o") + 1], "w") as o:
    for e in i.infolist():
        if e.filename not in drop:
            o.writestr(e, i.read(e))
"""


def board(text, name):
    """Valor literal de uma variável do BoardConfig.mk."""
    return re.search(rf"^{name} := (.+)$", text, re.M).group(1).strip()


def target_files(top, device, backup):
    config = (device / "BoardConfig.mk").read_text()
    group = board(config, "BOARD_SUPER_PARTITION_GROUPS")
    logical = ["odm", "product", "system", "system_dlkm", "system_ext", "vendor", "vendor_dlkm"]
    size = {k: board(config, f"BOARD_{v}_PARTITION_SIZE") for k, v in
            {"boot": "BOOTIMAGE", "cache": "CACHEIMAGE", "dtbo": "DTBOIMG", "recovery": "RECOVERYIMAGE", "super": "SUPER"}.items()}  # fmt: skip
    info = {
        "recovery_api_version": 3, "fstab_version": 2, "ab_update": "false", "blocksize": PAGE,
        "board_uses_vendorimage": "true", "blockimgdiff_versions": "3,4", "use_dynamic_partitions": "true",
        "build_super_empty_partition": "true",
        "super_partition_size": size["super"], "super_metadata_device": "super", "super_partition_groups": group,
        f"super_{group}_group_size": board(config, f"BOARD_{group.upper()}_SIZE"),
        f"super_{group}_partition_list": " ".join(logical), "dynamic_partition_list": " ".join(logical),
        "boot_size": size["boot"], "recovery_size": size["recovery"], "dtbo_size": size["dtbo"], "cache_size": size["cache"],
        "ota_override_device": board(config, "TARGET_OTA_ASSERT_DEVICE"), "tool_extensions": "device/samsung/r8q/misc",
    }  # fmt: skip
    prop = "\n".join(["ro.build.fingerprint=samsung/lineage_r8q/r8q:17/TESTE/1:userdebug/test-keys", "ro.product.device=r8q",
                      "ro.build.product=r8q", "ro.build.version.release=17", "ro.build.version.sdk=37", "ro.build.date.utc=1798675200",
                      "ro.build.version.security_patch=2026-12-01", "ro.build.id=TESTE", "ro.build.version.incremental=1",
                      "ro.build.type=userdebug", "ro.build.tags=test-keys", "ro.build.date=TESTE",
                      "ro.treble.enabled=false",  # sem HALs, não há VINTF para conferir
                      ""])  # fmt: skip
    files = {
        "META/misc_info.txt": "".join(f"{k}={v}\n" for k, v in info.items()),
        "META/releasetools.py": (device / "misc/releasetools.py").read_bytes(),
        "RADIO/r8q-install.sh": (device / "misc/r8q-install.sh").read_bytes(),
        "RECOVERY/RAMDISK/etc/recovery.fstab": (device / "configs/fstab/fstab.r8q").read_bytes(),
        "RECOVERY/RAMDISK/system/etc/recovery.fstab": (device / "configs/fstab/fstab.r8q").read_bytes(),
        "VENDOR/recovery-from-boot.p": b"",
        **{f"INSTALL/bin/{n}": (backup / n).read_bytes() for n in ("backuptool.sh", "backuptool.functions")},
        "SYSTEM/build.prop": prop, "SYSTEM/bin/updater": b"\x7fELF nao executavel",
        "IMAGES/boot.img": fixtures.boot(), "IMAGES/recovery.img": fixtures.boot(), "IMAGES/dtbo.img": fixtures.dtbo(fixtures.overlay_tree()),
        "IMAGES/unsparse_super_empty.img": fixtures.super_empty(),
    }  # fmt: skip
    for n, name in enumerate(logical, 1):
        files[f"IMAGES/{name}.img"] = b"".join(struct.pack("<I", n * 1000 + b) * (PAGE // 4) for b in range(8 * n))
    # O build grava um build.prop por partição. O r8q não tem odm_dlkm, que cai dentro de vendor.
    for part in ("VENDOR", "PRODUCT", "SYSTEM_EXT", "ODM", "VENDOR_DLKM", "VENDOR/odm_dlkm", "SYSTEM_DLKM"):
        files[f"{part}/etc/build.prop"] = f"ro.{Path(part).name.lower()}.build.id=TESTE\n"
    # O gerador do crDroid exige a versão da ROM, que vem de vendor/lineage/config/version.mk.
    files["PRODUCT/etc/build.prop"] += "".join(f"{k}={v}\n" for k, v in {
        "ro.crdroid.build.version": "13.2", "ro.product.product.name": "lineage_r8q", "ro.product.product.manufacturer": "samsung",
        "ro.product.product.device": "r8q", "ro.product.product.brand": "samsung", "ro.product.product.model": "TESTE"}.items())  # fmt: skip
    for name, data in files.items():
        path = top / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    ws, out = (Path(p).resolve() for p in sys.argv[1:])
    make, device = ws / "build/make", ws / "device/samsung/r8q"
    if out.exists():
        sys.exit(f"{out} já existe")
    sys.path.insert(0, str(make / "tools/releasetools"))
    # Os *_pb2.py da árvore são de um protoc antigo.
    os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"
    # Só a verificação de APEX usa este módulo, gerado pelo Soong.
    sys.modules["apex_manifest"] = types.ModuleType("apex_manifest")
    sys.modules["apex_manifest"].ParseApexManifest = None
    import common
    import non_ab_ota

    with tempfile.TemporaryDirectory(prefix="r8q-ota-") as tmp:
        host = Path(tmp) / "bin"
        host.mkdir()
        (Path(tmp) / "zip2zip.py").write_text(ZIP2ZIP)
        for name, command in {"unpack_bootimg": f'python3 -B "{ws}/system/tools/mkbootimg/unpack_bootimg.py"', "toybox": "",
                              "zip2zip": f'python3 -B "{tmp}/zip2zip.py"'}.items():  # fmt: skip
            (host / name).write_text(f'#!/bin/sh\nexec {command} "$@"\n')
            (host / name).chmod(0o755)
        os.environ["PATH"] = f"{host}:{os.environ['PATH']}"
        top = Path(tmp) / "tf"
        target_files(top, device, ws / "vendor/lineage/prebuilt/common/bin")
        o = common.OPTIONS
        for k, v in {"no_signing": False, "package_key": None, "device_specific": None, "extra_script": None, "extracted_input": None,
                     "wipe_user_data": False, "two_step": False, "backuptool": True, "verify": False, "oem_dicts": None, "oem_no_mount": False,
                     "updater_binary": str(top / "SYSTEM/bin/updater"), "worker_threads": 1, "block_based": True, "full_radio": False,
                     "full_bootloader": False, "stash_threshold": 0.8, "skip_compatibility_check": True, "incremental_source": None,
                     "include_secondary": False, "downgrade": False, "log_diff": None, "cache_size": None, "retrofit_dynamic_partitions": False,
                     "output_metadata_path": None, "disable_fec_computation": False, "force_non_ab": True, "boot_variable_file": None,
                     "partial": None, "custom_images": {}, "disable_vabc": False, "spl_downgrade": False, "vabc_downgrade": False,
                     "enable_vabc_xor": True, "force_minor_version": None, "compressor_types": None, "security_patch_level": None,
                     "max_threads": None, "vabc_cow_version": None, "vabc_compression_param": None}.items():  # fmt: skip
            setattr(o, k, v)
        o.info_dict = common.LoadInfoDict(str(top))
        non_ab_ota.GenerateNonAbOtaPackage(str(top), str(out))
        common.Cleanup()
    print(out)


if __name__ == "__main__":
    os.umask(0o022)
    main()
