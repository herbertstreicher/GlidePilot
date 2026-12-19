"""Bundle an ARM64 python-build-standalone 3.12 tree with dependencies installed."""
from pathlib import Path
import argparse
import plistlib
import shutil
import subprocess
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent


def icon(path):
    image = Image.new("RGBA", (1024, 1024))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((55, 55, 968, 968), radius=210, fill="#101c30")
    d.rounded_rectangle((69, 69, 954, 954), radius=199, outline="#28435b", width=6)
    d.arc((207, 207, 818, 818), 64, 207, fill="#218f94", width=33)
    d.arc((207, 207, 818, 818), 216, 250, fill="#59d8c0", width=33)
    d.polygon([(232, 484), (824, 210), (451, 554)], fill="#cdfbf2")
    d.polygon([(451, 554), (824, 210), (617, 779)], fill="#54d9ba")
    d.polygon([(451, 554), (418, 684), (521, 650)], fill="#209597")
    image.save(path, format="ICNS")


def build(runtime, dest, compiler):
    bundle = dest / "GlidePilot.app" / "Contents"
    binary = bundle / "MacOS" / "GlidePilot"
    resources = bundle / "Resources"
    pilot = resources / "pilot"
    binary.parent.mkdir(parents=True)
    pilot.mkdir(parents=True)
    subprocess.run([*compiler, "-Os", "-arch", "arm64", "-mmacosx-version-min=13.0",
                    str(HERE / "main.c"), "-o", str(binary)], check=True)
    data = dict(CFBundleName="GlidePilot", CFBundleDisplayName="GlidePilot 0.11.2",
                CFBundleExecutable="GlidePilot", CFBundlePackageType="APPL",
                CFBundleIconFile="GlidePilot.icns", CFBundleIdentifier="local.glidepilot.optic",
                CFBundleShortVersionString="0.11.2", CFBundleVersion="38", NSHighResolutionCapable=True,
                LSMinimumSystemVersion="14.0",
                NSMicrophoneUsageDescription="Use local voice recognition or send microphone audio to OpenAI when you explicitly start Stream.",
                NSScreenCaptureUsageDescription="Share target window images, or all active displays while streaming to OpenAI.")
    (bundle / "Info.plist").write_bytes(plistlib.dumps(data))
    icon(resources / "GlidePilot.icns")
    for f in SOURCE.glob("*.py"):
        shutil.copyfile(f, pilot / f.name)
    (pilot/"tests/fixtures").mkdir(parents=True)
    shutil.copyfile(SOURCE/"tests/fixtures/live_question.wav",pilot/"tests/fixtures/live_question.wav")
    shutil.copyfile(SOURCE/"tests/fixtures/action_question.wav",pilot/"tests/fixtures/action_question.wav")
    shutil.copytree(SOURCE / "speech_model", pilot / "speech_model")
    for test in ("gui_smoke.py", "voice_smoke.py"):
        shutil.copyfile(SOURCE / "tests" / test, pilot / test)
    shutil.copyfile(SOURCE / "README.md", resources / "README.md")
    private = resources / "runtime"
    shutil.copytree(runtime / "lib", private / "lib", symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "pkgconfig", "pip", "pip-*.dist-info"))
    (private / "bin").mkdir()
    shutil.copy2(runtime / "bin/python3.12", private / "bin/python3.12")
    helper=bundle/"Helpers"/"GlidePilot Test Pad.app"/"Contents"
    (helper/"MacOS").mkdir(parents=True)
    subprocess.run([*compiler, "-Os", "-arch", "arm64", "-mmacosx-version-min=13.0",
                    str(HERE / "pad.c"), "-o", str(helper/"MacOS"/"TestPad")],check=True)
    (helper/"Info.plist").write_bytes(plistlib.dumps(dict(CFBundleName="GlidePilot Test Pad",
        CFBundleExecutable="TestPad",CFBundlePackageType="APPL",CFBundleVersion="2",
        CFBundleIdentifier="local.glidepilot.verificationpad",NSHighResolutionCapable=True)))
    subprocess.run(["codesign","--force","--sign","-",str(helper.parent)],check=True)
    subprocess.run(["codesign", "--force", "--sign", "-", str(bundle.parent)], check=True)
    subprocess.run(["codesign", "--verify", "--strict", str(bundle.parent)], check=True)
    subprocess.run([str(binary), "--smoke-test"], check=True, timeout=90)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--compiler", nargs="+", default=["cc"])
    options = parser.parse_args()
    build(options.runtime.resolve(), options.destination.resolve(), options.compiler)
