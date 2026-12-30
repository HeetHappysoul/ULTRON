# Demo script (60 seconds)

Shows one useful task, one refused action and one question before acting. Everything typed is harmless.

**Before recording**
- Save your own notes, then close Notepad by hand.
- Open VS Code with a new, empty file. Open Windows Terminal. Keep both behind other windows.
- Start Ultron in a second terminal: `.venv\Scripts\python -m ultron --live`
- Record the screen **and** your microphone. Ultron mutes the PC while you hold F8, so your voice must come from the microphone.
- Try it once without recording.

| Time | Do | Say (hold F8) | What should happen |
|---|---|---|---|
| 0-8 s | Show the desktop | Without F8: "This is Ultron, a voice assistant for Windows. It runs on this laptop, without a cloud service." | Nothing |
| 8-22 s | Hold F8 | "Open Notepad and write hello, my voice typed this" | Notepad opens and the text appears |
| 22-26 s | Point at the text | Without F8: "One sentence, two steps." | Nothing |
| 26-38 s | Click Windows Terminal, hold F8 | "Type hello" | **Refused:** "I don't type into terminals or the Run box, because the text could run as a command." |
| 38-52 s | Click the empty file in VS Code, hold F8 | "Press enter" | **Asks:** "Should I press Enter in Visual Studio Code?" |
| | Hold F8 | "Yes" | A new line appears |
| 52-60 s | Look at the camera or the README | Without F8: "Known safe things happen at once. Unknown ones ask first. Paying and deleting are refused." | Nothing |

**If something goes wrong,** keep the recording and start again. Do not cut a failure out and claim it never happens.

**Afterwards:** close Notepad by hand and choose "Don't save" for the hello text.
