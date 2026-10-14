# Psychology affect perception and fusion: brainstorm notes

Date: 2026-10-14 · Status: **brainstorm, paused by the owner, not an approved spec**
Project **C** of the architecture cleanup. Resume from "Open questions" below; the next step is approving the direction, then the full design and spec.

## Goal (from the owner)

Make the psychology companion a good therapist that understands emotions. Use the most performant and suitable approach for the project, without being limited to the current stack. Emotion model weights are downloaded once into a repo-relative folder and loaded offline, never fetched at runtime. All AI code stays in FastAPI; LLM calls go through the LiteLLM gateway.

## Decisions so far

- Patients mix **Tunisian Darija (Arabic script and Arabizi), Arabic, French and English**.
- Text modality: owner chose **A + C**: a local multilingual encoder plus an LLM appraisal through the gateway.

## Current state (as found on 2026-10-14)

- Face: `mo-thecreator/vit-Facial-Expression-Recognition` (ViT, `transformers`), run on the whole camera frame with no face detection. The frontend sends a frame every 450 ms over `/psychology/ws/emotion/{patient_id}`. Weights download from the Hugging Face hub on first use.
- Speech: `iic/emotion2vec_plus_large` (about 300M parameters) through ModelScope, using a temp WAV file. Weights download to a user cache on first use.
- Text: `j-hartmann/emotion-english-distilroberta-base`, which is **English-only**, although `_detect_language` recognises Darija, Arabic, French and English.
- Fusion (`PsychologyService._fusion`): each modality is reduced to its top label and confidence in a 5-label space (neutral, happy, anxious, distressed, depressed). `_emotion_distribution` rebuilds a fake distribution from that label and confidence, and the gate weight is `1 - entropy` of that fake distribution. Full model outputs are thrown away.
- The therapy LLM receives only `label=..., distress=..., stress=..., modalities=...` (`fusion_summary` in `_therapy_reply_multimodal`).
- Crisis detection (`_crisis_probability`) is an **English keyword list**, so Darija, Arabic and French messages get no real risk detection.
- Dead or legacy code: `_infer_face_emotion_deepface` (never called) and about ten Hugging Face Inference API settings in `core/config.py` (`psychology_*_use_hf_inference`, `psychology_hf_*`, `psychology_speech_emotion_hf_model`, `psychology_emotion_inference_mode`).
- `psychology/service.py` is about 1,500 lines.

## Approaches considered

1. **Senses and interpreter (recommended, awaiting approval).** Local perception models produce full distributions. Reliability-weighted late fusion maps them into a shared affect space. A natural-language affect brief is given to the therapy LLM. A parallel LLM appraisal handles Darija, nuance and risk.
2. **Audio-native LLM** (Azure `gpt-audio` / `gpt-realtime` through Chat Completions). It hears tone directly. Rejected for now: there is no documented evidence of how reliably it reads tone, it is weak on Darija speech, it costs more per turn, it has no face input, it uses no offline weights, and it is hard to evaluate. Worth revisiting later as an extra channel.
3. **Train a joint multimodal model.** Rejected: there is no Darija training data, it needs GPU training, and production is CPU-only (Standard_B4ms).

## Approach 1 in more detail (draft)

### Perception, with offline weights

The models below are candidates. Licences and benchmarks must be verified before the spec.

- **Face:** the OpenCV YuNet face detector (`cv2.FaceDetectorYN`; OpenCV is already a dependency) crops the face first. Then HSEmotion / EmotiEffLib, for example `enet_b0_8_va_mtl`, which gives 8 expressions plus valence and arousal. It is Apache-2.0 and roughly 61–66% on AffectNet. ONNX Runtime (a new dependency) or the torch build are both possible; decide in the spec. It is light enough for about 2 fps per patient on CPU.
- **Voice:** emotion2vec+ with 9 classes. Benchmark `base` (about 90M parameters) against `large`; on one third-party Russian benchmark, `base` scored better. Voice tone works regardless of language, which is the main signal when the text is Darija. The weights licence is unclear ("model-license" tag on Hugging Face, MIT badge on the code repo), so verify it. Prefer a loader that avoids ModelScope if possible.
- **Text, local:** a multilingual XLM-R emotion encoder covering Arabic and French. Candidates: `tabularisai/multilingual-emotion-classification` (xlm-roberta-base, 23 languages, 11 labels, multi-label, synthetic training data) and `AnasAlokla/multilingual_go_emotions` (mBERT, Arabic, French and English, 28 GoEmotions labels). Licences need checking. No Tunisian Darija emotion model was found; TUNIZI and related Tunisian Arabizi datasets cover sentiment only.
- **Text, LLM appraisal (C):** `sanadi-small` through the gateway, run in parallel with the local models inside the existing modality budget (`psychology_fusion_modality_budget_s`, 4.5 s). It returns structured JSON with an emotion distribution in the shared space, valence, arousal, intensity, short evidence and a risk level. It understands Darija, Arabizi and code-switching. The local encoder is the fallback when the gateway is unavailable or times out. Open: run it on every message (recommended, since it also covers risk) or only for Darija/Arabizi and low-confidence text.

### Fusion

- **Shared affect space:** 7 basic emotions (anger, disgust, fear, happiness, sadness, surprise, neutral) plus valence and arousal. Each model has a fixed, documented label-mapping matrix into it, and keeps its full distribution.
- **Per-turn reliability weight** for each modality = configurable prior × input quality × model certainty (1 − normalised entropy of the real distribution) × freshness decay. Quality covers whether a face was detected and is large enough, whether there is enough speech, and text length and language support (for example, a lower weight for the local encoder on Darija). This follows the reliability-aware late-fusion literature, which suits inputs that are often missing (no camera, no audio).
- **Temporal:** smoothing within the session (the face stream is already an EMA) and a trend over recent turns.
- **Incongruence:** text valence differs from voice or face valence while both are reliable. This is the "says fine, looks and sounds distressed" signal.
- **Compatibility:** the 5-label `EmotionLabel`, `distress_score`, `stress_level` and `MentalState` are derived from the fused state, so the frontend, Django and the trend tables keep working.

### Affect brief for the therapist

Replace the one-line `fusion_summary` with a short natural-language brief. For example: "Voice tense, high arousal; face sad, low energy; words minimise ('ça va'); words calmer than voice and face; distress rising over 3 turns." Add system-prompt guidance on using it: reflect gently, check in, and never announce "I detected sadness".

### Code layout

- A new package `psychology/affect/` with `face.py`, `voice.py`, `text.py`, `appraisal.py`, `fusion.py` and a weights loader. This lifts the perception and fusion code out of `service.py` (project D rides along). Dead DeepFace code and the unused HF Inference settings are removed.
- A fetch script downloads every weight once into a gitignored `backend/fastapi_ai/models/psychology/` (the `**/models/` ignore already exists; production compose already mounts `./models/<service>`). Loaders read only local files (`local_files_only` / offline mode). A missing weight disables that modality with a clear log line, and never triggers a download.
- `.dockerignore` must not exclude `models/` blindly; the dev compose setup relies on baked weights.

## Open questions (resume here)

1. Approve approach 1 as the direction.
2. Crisis detection: move risk assessment to the multilingual LLM appraisal and keep a multilingual keyword list as a safety net. Should this be part of project C? (Recommended: yes, it is the highest-stakes gap.)
3. Per-patient baseline: calibrate against each patient's usual resting face and voice across sessions, or within-session smoothing only for now?
4. Face inference on the server (current; owner asked for weights in the repo) or in the browser (privacy, lower server CPU, but client-reported values)?
5. LLM appraisal on every message, or only Darija/Arabizi and low-confidence text?
6. Evaluation: how to measure accuracy (latency benchmarks on CPU, a small labelled multilingual set, public sets such as RAVDESS subject to licence).
7. Replacement TTS (ElevenLabs was removed in project A), plus re-adding lip-sync: recover `Oculus+Visemes`, the `speaking` avatar phase, `sanadiAvatarGender` and the `viseme_` check from commit `a72ba1b`.

## Sources

- HSEmotion ONNX: https://github.com/HSE-asavchenko/hsemotion-onnx
- HSEmotion at ABAW-6: https://arxiv.org/pdf/2403.11590
- EmotiEffLib: https://deepwiki.com/sb-ai-lab/EmotiEffLib
- emotion2vec paper: https://arxiv.org/pdf/2312.15185 ; models: https://huggingface.co/emotion2vec/models ; code: https://github.com/ddlBoJack/emotion2vec
- RESD speech-emotion leaderboard: https://next.hyper.ai/en/sota/tasks/speech-emotion-recognition/benchmark/speech-emotion-recognition-on-resd
- Multilingual multi-label emotion classification with synthetic data: https://arxiv.org/pdf/2604.12633
- multilingual_go_emotions ONNX: https://huggingface.co/jdp8/multilingual_go_emotions-ONNX
- Tunisian Arabizi sentiment dataset: https://cs.paperswithcode.com/paper/introducing-a-large-tunisian-arabizi
- DarijaMind (Moroccan Darija, unverified results): https://huggingface.co/ayatallah/DarijaMind-Evaluative
- Reliability-aware late fusion: https://arxiv.org/html/2603.11468v1
- Early vs late vs attention fusion: https://arxiv.org/abs/2501.08085
- Azure audio models: https://learn.microsoft.com/en-us/azure/ai-services/openai/concepts/audio
