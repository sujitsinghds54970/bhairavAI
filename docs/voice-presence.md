# Bhairav Voice Presence

## Wake-engine selection

The requested activation sentence is `"Hey Bhairav, let's get to the work."`.
The repository does not currently contain a verified full-sentence wake asset,
so it must not be treated as production-active. This implementation preserves
the separate short wake candidate and the private verification gate until real
microphone validation is completed.

The browser implementation retains **Porcupine 4 Web/WASM** and
`@picovoice/web-voice-processor`. The package is Apache-2.0 licensed. Porcupine
requires a vendor AccessKey and commercial terms must be reviewed for the
deployment. Wake assets remain local to the browser and ambient audio is not
sent to the Bhairav server while listening for a wake phrase.

A staged **Sherpa-ONNX/Sherpaw** candidate is included for independent browser
WASM research. Its runtime package and Chinese/English Zipformer pack are
Apache-2.0-tagged, but `Hey Bhairav` is not currently enabled because exact
keyword tokens, held-out accuracy, and false-wake rates have not been
validated. The metadata remains disabled and the hook reports the phrase as
unavailable rather than silently detecting or substituting another phrase.

OpenWakeWord remains available only as a legacy adapter. It is not active for
Hey Bhairav because no verified Hey Bhairav ONNX model exists.

## Required vendor setup

1. Create or sign in to a Picovoice Console account.
2. Create a custom Porcupine keyword for `Hey Bhairav`.
3. Train language `en`.
4. Select target platform `Web (WASM)`.
5. Download the `.ppn` keyword file.
6. Download the matching `porcupine_params.pv` parameter file.
7. Set `NEXT_PUBLIC_PICOVOICE_ACCESS_KEY` in the web build environment.

The AccessKey is a browser-side credential. Follow Picovoice's approved client
distribution model. Do not place server-only secrets in `NEXT_PUBLIC_*`
environment variables.

## Asset placement

Place assets at:

```text
apps/web/public/models/hey_bhairav.ppn
apps/web/public/models/porcupine_params.pv
```

Then update `apps/web/public/models/wake-word.json`:

```json
{
  "enabled": true,
  "engine": "porcupine",
  "phrase": "Hey Bhairav",
  "model_file": "hey_bhairav.ppn",
  "model_format": "ppn",
  "engine_model_file": "porcupine_params.pv",
  "model_checksum": "SHA256_HEX",
  "engine_model_checksum": "SHA256_HEX",
  "language": "en",
  "target_platform": "web-wasm",
  "model_version": "1",
  "license_reference": "YOUR_APPROVED_PICOVOICE_LICENSE_REFERENCE",
  "status": "Ready"
}
```

Compute hashes with:

```bash
shasum -a 256 apps/web/public/models/hey_bhairav.ppn
shasum -a 256 apps/web/public/models/porcupine_params.pv
python3 scripts/validate_wake_model.py
```

The validator rejects disabled, unknown-engine, wrong-format, missing-file,
target-platform, and checksum mismatch configurations.

## Browser pipeline

The hook requests microphone permission, uses
`@picovoice/web-voice-processor` for 16 kHz mono frames, processes frames locally
through Porcupine WebAssembly, records a bounded pre-roll and command buffer,
stops the wake listener, verifies the existing Owner session in the frontend,
and starts `/api/v1/voice/ws/voice-assistant`.

The backend performs independent session, tenant, active-user, role, and
origin validation. A valid wake event never creates or rotates authentication.
Owner voice-assistant WebSocket connections require a short-lived permit issued
only after the private sentence credential is verified. Wake detection and the
permit are separate credentials, and all protected endpoints still enforce the
existing session authorization independently.

## Security

- PUBLIC/MEMBER/ADMIN users cannot use the Owner voice-assistant WebSocket.
- Legacy `/auth/voice/verify` and `/auth/voice-login` routes return 410.
- The browser stores no wake event as an authentication credential.
- Voice biometrics remain disabled and are not authorization proof.
- Consequential actions continue through existing approval workflows.
- Public realtime voice is a separate route and entitlement.

## Manual Chrome/macOS test

1. Sign in with password or passkey.
2. Open `/chat`.
3. Enable Voice Presence in Owner Settings.
4. Grant microphone permission.
5. Confirm the interface displays `Hey Bhairav`.
6. Say `Hey Bhairav`.
7. Speak a private command immediately after the wake phrase.
8. Confirm the existing Owner assistant history and memory are used.
9. Confirm the spoken response uses the voice pipeline.
10. Ask a follow-up.
11. Test barge-in if enabled.
12. Disable Voice Presence and confirm the microphone track stops.
13. Repeat with MacBook, Bluetooth headset, TV noise, Hey Jarvis, Hey Siri,
    Hey Google, and ordinary conversation as negative samples.

Measure false activation rate per hour, missed detections, p50/p95 activation
latency, and browser CPU/memory only after real recordings exist.
