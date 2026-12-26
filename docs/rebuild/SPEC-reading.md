# R65: the model reads a text for the owner

Requirement `R65`. Code: `src/sakura/reading.py`, `reading_cli.py`, `palette.py`. Tests: `tests/test_reading.py`.

- **No tools.** One request, to a model on this computer whose files were verified. A text can hold instructions; without tools they can do nothing, and the text is fenced.
- **Quotes are checked by code.** The model has to copy the passages it relies on. One that is not in the text, apart from spaces and punctuation, is left out and counted.
  Without any that holds, the answer is marked as not proven. A real quote does not prove that the answer follows from it.
- **Long texts:** a paper is cut to the parts that share the most telling words with the question, and it is said how many were read. A page is read in up to six parts.
- **`sakura try`** runs the owner's own command with their rights, passes its output through to standard error, and keeps the exit code. Only the last 400 lines go to the
  model, without known secrets. Programs that need a terminal for their output see a pipe.
- **`sakura palette`** needs `fzf`. A command that is chosen shows its help; it does not run.
