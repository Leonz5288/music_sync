# Record 0003: Signal analysis is a quality gate, not a provenance certificate

## Decision

Analyze decoded samples in two independent ways: upper-band spectral energy and the ratio of non-zero lower 16-bit values in decoded high-bit-depth PCM. Produce cautious evidence labels instead of binary “real/fake” claims.

## Why

A 24/96 FLAC can be a genuine higher-resolution transfer with little ultrasonic energy, while a 16/44.1 source can be upsampled and dithered to look superficially high-resolution. A hard spectral cut plus exactly padded low bits is strong contrary evidence; either test alone is not conclusive.

## Output policy

`likely-upsampled-from-16bit` and `possible-lossy-source` are separated from normal lossless folders when a report is provided to the library builder. `possible-upsample` is kept in its technical class but reported for review. Nothing is deleted, downsampled, or retagged.

## Operational constraint

Full codec support requires ffmpeg for deterministic decode to PCM and numpy for FFT calculations. The module fails per file with an actionable error when either prerequisite is absent.
