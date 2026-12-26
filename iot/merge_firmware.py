"""PlatformIO post-build script to create a merged 4MB ESP32 flash image for Wokwi."""

import os
import subprocess

Import("env")  # noqa: F821


def _build_merged_firmware(source, target, env) -> None:
    build_dir = env.subst("$BUILD_DIR")
    app_bin = str(target[0])
    merged_bin = os.path.join(build_dir, "merged-firmware.bin")

    esptool_dir = env.PioPlatform().get_package_dir("tool-esptool") or ""
    esptool_exe = os.path.join(esptool_dir, "esptool.exe")
    esptool_py = os.path.join(esptool_dir, "esptool.py")

    if os.path.isfile(esptool_exe):
        cmd = [esptool_exe]
    elif os.path.isfile(esptool_py):
        cmd = [env.subst("$PYTHONEXE"), esptool_py]
    else:
        raise FileNotFoundError(f"Could not locate esptool in {esptool_dir}")

    cmd.extend(
        [
            "--chip",
            "esp32",
            "merge-bin",
            "-o",
            merged_bin,
            "--flash-mode",
            "dio",
            "--flash-freq",
            "40m",
            "--flash-size",
            "4MB",
        ]
    )

    for offset, image_path in env.get("FLASH_EXTRA_IMAGES", []):
        resolved_path = env.subst(str(image_path))
        cmd.extend([str(offset), resolved_path])

    app_offset = env.get("ESP32_APP_OFFSET", "0x10000")
    cmd.extend([str(app_offset), app_bin])

    print(f"Generating merged flash image for Wokwi: {merged_bin}")
    subprocess.run(cmd, check=True)


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", _build_merged_firmware)  # noqa: F821
