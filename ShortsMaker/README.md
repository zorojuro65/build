# AI Shorts Maker (v0.1, not yet tested on Windows)

## Get the installer
1. Create a GitHub repository and upload everything in this folder, including `.github`
   (GitHub Desktop is the easiest way to keep that hidden folder).
2. Open Actions > Build installer and wait for it to finish.
3. Download the AIShortsMakerSetup artifact, unzip it and run the .exe.
   It is unsigned, so Windows SmartScreen will warn you (More info > Run anyway).

## After installing
- Install Ollama and run `ollama pull llama3.1:8b` (needed for translation; improves titles and free-form edits).
- Put royalty-free music in `%USERPROFILE%\ShortsMaker\music`. Follow each track's credit rules (NCS requires credit).
- The first run downloads the Whisper speech model. An up-to-date NVIDIA driver enables GPU use.
- Only process videos you own or have permission to reuse.

## Modules
core.py (pipeline), editor.py (prompt commands), app.py (interface).
