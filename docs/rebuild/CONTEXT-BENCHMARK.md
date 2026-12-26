# How long a context this laptop can really use

26 December 2026, RTX 4060 Laptop (8 GiB), Qwen4 IQ3_XXS, llama.cpp v1.2.0, profile `expert-cache-*` (3 GiB expert cache).
`scripts/benchmark_context.py`, raw results in `bench-results/context.json`. One run for each size. Each context was filled
with text that hides five facts at 5, 25, 50, 75 and 95 % of its length.

| Context | Filled with | Reading | Writing, short | Writing, full | Facts found | Second question | GPU |
| ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| 8,192 | 7,988 | 694 tok/s | 41.7 tok/s | 37.6 tok/s | 5 of 5 | 0.8 s | 7,076 MiB |
| 16,384 | 15,956 | 716 | 41.6 | 36.7 | 5 of 5 | 0.8 s | 7,072 |
| **32,768** | 32,196 | 702 | 40.6 | 37.4 | 5 of 5 | 0.9 s | 7,054 |
| 65,536 | 65,346 | 637 | 35.6 | 31.3 | 5 of 5 | 0.7 s | 7,112 |
| 131,072 | not measured | – | 23.1 | – | – | – | 7,072 |

- **32K is the default** for every role: four times 8K, and the difference in speed is within what one run can show.
- **64K is the extended mode** (`context_mode = "extended"`, `--extended-context`): about 15 % slower.
- At 128K the test text was longer than the context, so the server refused it. It was not repeated: writing had already fallen
  to about half.
- Only reading takes longer, and only when there is something to read: about 46 s for a full 32K, once. After that the cache holds it.
- Finding five planted numbers is an easy test. It shows that the text is read, not that the model reasons well over all of it.
- Only the IQ3_XXS file was measured. The two larger files keep 8K and 16K.
