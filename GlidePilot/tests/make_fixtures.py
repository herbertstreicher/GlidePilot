"""Generate the two synthetic questions locally. No audio input or API access."""
from pathlib import Path
import subprocess
import tempfile
import wave

QUESTIONS = {
    "live_question.wav": "What two words do you see on the screen?",
    "action_question.wav": "Type green apple in TextEdit.",
}


def prepare(folder=None):
    folder = folder or Path(__file__).resolve().parent / "fixtures"
    for name, question in QUESTIONS.items():
        target = folder / name
        if target.is_file():
            continue
        with tempfile.TemporaryDirectory(dir=folder) as work:
            path = Path(work) / name
            subprocess.run(
                ["/usr/bin/say", "-v", "Samantha", "-o", str(path),
                 "--file-format=WAVE", "--data-format=LEI16@48000", question],
                check=True, timeout=20, env={"PATH": "/usr/bin:/bin"},
            )
            with wave.open(str(path), "rb") as audio:
                if audio.getparams()[:3] != (1, 2, 48000) or not audio.getnframes():
                    raise ValueError(f"Unexpected speech format for {name}")
            path.replace(target)


if __name__ == "__main__":
    prepare()
