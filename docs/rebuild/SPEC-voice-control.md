# Voice control

Asked for by the owner on 27 December 2026 (`OWNER-DECISIONS.md`). For the owner's guide see `docs/guide/talking.md`.

## Parts

| File | What it does |
| --- | --- |
| `scripts/install-voice.sh`, `voice-requirements.txt` | the program and its models, with pinned checksums, into `~/.local/share/sakura/voice` |
| `voice_worker.py` | speech detection, recognition and voices; in `bwrap` without a network, reads only its own folder |
| `ears.py` | the microphone and loudspeaker programs, and the pipe to the worker. The only place that has sound |
| `talk.py` | being called, spoken forms, approvals, the conversation. No sound, so the tests cover it whole |
| `talk_cli.py` | `sakura talk`, `sakura listen`, the service |

What is heard goes through `HotkeySession`, so policy, approvals, verification and audit are the ones of the window.

## What was measured

Ryzen 7 8845HS, 27 December 2026. The test set: 435 utterances in quiet and with white noise, spoken by 21 synthetic voices (17 of them spoke all 22
sentences, all 21 the calls). **No human voices, accents or rooms were measured.**

| Recogniser | Time for one sentence | Calls missed, quiet | Calls missed, noise | False calls |
| --- | --- | --- | --- | --- |
| Moonshine base | 51 ms | 5 of 84 | 25 of 84 | 0 |
| Parakeet TDT 0.6B v2 | 147 ms | 3 of 84 | 13 of 84 | 0 |
| **Parakeet TDT 0.6B ultra** | 119 ms | 0 of 84 | 5 of 84 | 0 |

The two keyword spotters of sherpa-onnx found "Sakura" in 0 to 6 of 21 voices, whatever the threshold. So the name is looked for in the recognised text, by its consonants
(`called`). The cost is that speech in the room is recognised, in memory, to find out whether it is for Sakura.

| Voice | Time for 6 seconds of speech | License |
| --- | --- | --- |
| Piper (jenny) | 0.2 s | own terms of the data set |
| Supertonic 3 | 0.75 s for 7.6 s | MIT for the code |
| **Kokoro 82M, fp32** | 1.3 s | Apache-2.0 |
| Kokoro 82M, int8 | 4.7 s | Apache-2.0 |

Kokoro speaks sentence by sentence. From the last word to the start of an answer that needs no model: about 1.0 s, of which 0.8 s is the pause that ends a sentence.

sherpa-onnx is held at 1.13.8: with 2.0.4, Kokoro, Kitten and Piper made no sound with these models ("No lexicon available").

The voices of that set say "sack-you-ra". The owner says **Saa-ku-ra**, so the calls were made again with that sound, in two spellings: 168 calls. The recogniser then writes
Sarkora, Sakhara or Salkora too, which `_bones` allows for. Missed: 0 of 168 in quiet, 20 of 168 in noise.

Sakura herself is a woman (the owner, 27 December 2026): only female voices are offered, the desktop's own voice is asked for as female, and the Nepali voice was
chosen by its pitch (222 Hz; the first candidate, chitwan, has 144 Hz). `ears.for_the_voice` spells her name so that it is said Saa-ku-ra.

## Rules

1. The microphone is open only in `sakura talk`, `sakura voice record` and the service of `sakura listen on`.
2. Sound is never written to a disk. What is said without the name is shown and kept nowhere.
   A change that was said in plain words (`said.py`: a reminder, an expense, things for a list) is the owner's own command, so it is done at once and repeated aloud. "Undo that" runs at
   once only for a change of the last ten minutes in the owner's records, a list or the calendar, or for files that went to the trash; everything else about undo is decided on the screen.
   After a yes to one single thing the tool's own words are the answer (`HotkeySession._said_at_once`); a request with "and", a comma or a question goes back to the model.
3. A spoken yes counts only when `undoable()` holds (for a plan: when each of its steps can be undone), every value was read out, and it began after Sakura had finished speaking. Two tries, then it is a no.
4. No answers while the screen is locked, as far as the desktop says so (`org.freedesktop.ScreenSaver`).
5. What is in `talk.AT_ONCE`, and a timer, runs as the owner's own order when the whole sentence matches. Only harmless changes that are seen at once belong there.
6. Her own voice is taken out of the microphone by PipeWire's echo cancellation, which is loaded only while she listens. While somebody speaks over her she speaks at a fifth of her
   volume, because the first syllables otherwise come out damaged ("Tape" for "Stop"). Measured with a fake loudspeaker: four of four interruptions understood. In a conversation, two or more
   words that she is not saying herself interrupt without her name. Hands free, or without echo cancellation, what is heard then only counts as "stop" or a call by name, and only when Sakura is not saying those words itself.
