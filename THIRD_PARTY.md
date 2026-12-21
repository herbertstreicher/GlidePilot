# Third-party notices

The MIT license in the repository root applies to GlidePilot's original code. Dependencies installed through [requirements.txt](GlidePilot/requirements.txt) retain their own licenses. The OpenAI service is separate and requires the user's own account and API access.

## Optional local speech

The [model card](GlidePilot/speech_model/README.md) and token vocabulary in that directory accompany [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), exported and quantized by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models). Credit to NVIDIA and the sherpa-onnx project. These assets retain [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The included files are unchanged. See the [Silero VAD license](GlidePilot/speech_model/silero.LICENSE) for the optional [voice activity detector](https://github.com/snakers4/silero-vad).

Model weights are excluded from Git. The Mac archive bundles the verified weights. To enable the older local voice mode, place the three int8 ONNX graphs from the model card and `silero_vad.onnx` in `GlidePilot/speech_model/`. Run `shasum -a 256 -c speech-model.sha256` from the repository root to check the expected versions. The default Live API mode does not load these weights.

The Mac download also contains a standalone Python runtime, PyAV and bundled FFmpeg libraries. See the included licenses and source references in the Notices folder. The two sample questions used by the optional API check are synthesized on the user's Mac. No audio recordings are published.

## Windows preview

The portable Windows build uses the [Astral standalone CPython runtime](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215), Tcl/Tk and the pinned Windows wheels in windows/requirements.lock. See python/LICENSE.txt, the included package metadata and licenses, Notices/Media and Notices/Media-Sources. The English local model uses the same unmodified weights as macOS. Windows synthesizes the optional API test questions using SAPI. No recordings or account data are bundled.
