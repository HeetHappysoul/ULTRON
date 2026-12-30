# ULTRON

An offline voice assistant for Windows 11, written in Python. It opens and closes apps, types into the box you name, clicks things on the screen by name, searches the web, and controls sound, windows and timers. Your voice is turned into text on your own PC, never in the cloud, and every command is checked before it acts.

**Status: working prototype.** You can talk to it: hold a key, or say "Ultron", and it acts and answers out loud. It has been used live with a real microphone by one Indian English speaker (see [What works and what doesn't](#what-works-and-what-doesnt)).

[![CI](https://github.com/HeetHappysoul/ULTRON/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/HeetHappysoul/ULTRON/actions/workflows/ci.yml)

## Demo

> **Video not recorded yet.** A short screen recording will go here.

A small bar at the bottom of the screen shows what Ultron is doing:

![The bar while Ultron listens](docs/images/bar-listening.png)

![The bar asking before it closes an app](docs/images/bar-question.png)

![The bar after a command](docs/images/bar-done.png)

While it controls the PC, the edge of the screen turns dark. Esc stops it:

![The dark screen edge while Ultron works](docs/images/screen-edge.png)

Say "click" and a name. If several things match, or you say "show numbers", each one gets a number to say (sample drawing):

![Number tags on things that can be clicked](docs/images/number-tags.png)

This is real output from practice mode, where Ultron says what it would do and touches nothing. The left column is what was typed:

```text
hey ultron, what time is it                    Ultron: It's 9:45 AM.
open notepad and type hello world              Ultron: Practice mode. I would open Notepad and type: hello world.
remind me to check the oven in twenty minutes  Ultron: I'll remind you to check the oven in 20 minutes.
close this window                              Ultron: Should I close this window?
no                                             Ultron: Okay, I won't.
don't open chrome                              Ultron: Okay, I won't do anything.
```

## Why I built it

A program that presses keys for you can do real damage if it mishears a command or acts on the wrong window. ULTRON treats that as the main problem: every command must match a known rule, pass strict validation and become a visible plan before anything runs. Everything runs on the CPU, so it needs no graphics card, no account and no API key.

## How it works

```mermaid
flowchart TD
    K[Hold F8 and speak] --> S[Speech to text: Moonshine, on the CPU]
    H["Hands-free: say 'Ultron'"] --> S
    K -. while you talk .-> L[Read the names on the screen]
    S --> R{Known wording?}
    R -->|yes| A[An action from a fixed list]
    R -->|no| M[Small offline model finds the closest known command]
    R -->|"ordinary talk, or 'don't'"| N[Do nothing]
    M --> Q[Ask yes or no]
    M -->|nothing close| N
    A -->|risky or unsure| Q
    A -->|safe| P[Plan of small steps]
    Q -->|yes| P
    P --> D[Practice mode: only say the plan]
    P --> G[Check before each step]
    L -.-> G
    G --> W[Act in Windows]
    W --> V[Check the result and reply]
```

1. **Listen.** Holding F8 mutes the PC and records. In hands-free mode, Ultron acts only on speech with its name in it, or on the answer to its own question.
2. **Turn speech into text.** Moonshine does this on the CPU. If the sentence makes no sense, Ultron listens to the same recording once more with your app names as hints.
3. **Understand.** Fixed rules come first, so the same words always do the same thing. If no rule fits, EmbeddingGemma, a small offline model, finds the known command with the closest meaning. It writes nothing and cannot invent a command, and anything it suggests that would act needs a "yes".
4. **Plan.** The result must be one of a fixed list of actions with valid details. It becomes small steps, such as "open Notepad, wait until it is in front, type".
5. **Check, then act.** Esc is checked before every step. Typing stops if another window comes to the front, and nothing is typed, pasted or clicked in a terminal or the Windows Run box.
6. **Check the result.** After typing, Ultron reads the text back if the app allows it. An app that refuses to close is reported as still open. Then it answers out loud and on the bar.

**How clicking works.** Windows keeps a list of the names of buttons, links and files for screen readers, called UI Automation. Ultron asks for that list and matches the name you said, so there are no screenshots and no picture model. It starts reading when you press F8, so the list is usually ready when you let go. If several things match, each gets a number to say. Just before clicking, it looks the thing up again and makes sure nothing covers it.

| File | Job |
|---|---|
| `src/ultron/app.py` | The running assistant: talk key, hands-free and typed modes |
| `src/ultron/assistant.py` | The conversation: questions, answers, timers and replies |
| `src/ultron/understand.py` | Turns everyday wording into actions, and decides when to ask |
| `src/ultron/apps.py` | Lists the installed apps and decides which open window belongs to which app |
| `src/ultron/boxes.py` | Finds the text box you name, such as "the search box" |
| `src/ultron/targets.py` | Finds the button, link or file you name, and decides which ones to ask about or refuse |
| `src/ultron/meaning.py` | Matches new wordings to known commands by meaning, with a small offline model |
| `src/ultron/sounds.py` | Matches misheard app names by sound, with changes common in Indian English |
| `src/ultron/bar.py` | The on-screen bar and the dark screen edge: when they appear and what they say |
| `src/ultron/quiet.py` | Mutes the PC while you talk, and always brings the sound back |
| `src/ultron/paint.py` | Draws both as plain pixels, without touching Windows |
| `src/ultron/overlay.py` | See-through windows that can never be clicked or take focus |
| `src/ultron/router.py` | The original strict rules, checked before anything looser |
| `src/ultron/actions.py` | The list of allowed actions. Rejects everything else |
| `src/ultron/executor.py` | Builds the plan and runs the safety checks |
| `src/ultron/win_backend.py` | The only file that launches apps, sends keys or closes windows |
| `src/ultron/stt.py`, `speech.py` | Speech-to-text, and Windows' own voices for replies |
| `src/ultron/wake.py` | Finds speech in a live microphone stream and checks for "Ultron" |

## Setup

You need Windows 11, Git and Python 3.11. In PowerShell:

```powershell
git clone https://github.com/HeetHappysoul/ULTRON.git
cd ULTRON
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Start in practice mode. The first voice run downloads the speech model (about 138 MB). After that it works offline.

```powershell
.venv\Scripts\python -m ultron --get-model   # optional: 200 MB, understands more wordings
.venv\Scripts\python -m ultron --text        # type commands, no microphone
.venv\Scripts\python -m ultron               # hold F8, wait for the beep, speak
```

When you trust it, let it act:

```powershell
.venv\Scripts\python -m ultron --live
.venv\Scripts\python -m ultron --live --hands-free   # say "Ultron, ..." instead of holding a key
```

Esc stops the current action or speech. Ctrl+C quits. To use another talk key, change `ptt_key` in `config.toml`. Add `--no-bar` to hide the on-screen bar. While you hold the key, the PC's sound is muted, so music does not reach the microphone. Set `mute_while_talking = false` to turn that off. Ultron can open and close any app in your Start menu by name. Add your own websites in `config.toml`.

### Things to say

| | Examples |
|---|---|
| Apps and sites | "open Paint", "close Brave", "switch back to Paint", "open Chrome and Notepad", "take me to YouTube" |
| Search | "Google best pizza in Mumbai", "search YouTube for lofi music". On YouTube, GitHub or Google, "search for ..." searches that site in the same tab |
| Clicking | "click Sign in", "double click Downloads", "right click notes", "click the second link", "show numbers", then "seven" |
| Moving around | "go back", "refresh", "next tab", "zoom in", "scroll to the top", "press Escape", "press Tab three times" |
| Typing and editing | "type see you tomorrow", "type lofi music in the search box", "write how are you in Notepad", "undo that", "select all", "save" |
| Sound and music | "turn it down", "mute", "next song", "pause the music" |
| Windows and tabs | "minimize this window", "show the desktop", "snap this window to the left", "new tab", "scroll down" |
| Timers | "set a timer for five minutes", "how long is left?" |
| Questions | "what time is it?", "how much battery is left?", "what can you do?" |
| PC | "take a screenshot", "lock the computer" |

## Key decisions

The full list is in [docs/DECISIONS.md](docs/DECISIONS.md).

| Decision | Why | Trade-off |
|---|---|---|
| A near match runs only if it is safe | In testing, "delete everything" was close enough to "select everything" to run | Some correct commands need a "yes" first |
| Closing an app always asks, and works like clicking X | Apps can still offer to save. In a test, a window that refused was reported as still open | Closing takes one more "yes" |
| If an app asks to save, Ultron asks you | It says which text it is about and waits for "save", "don't save" or "cancel". A plain "yes" or "no" never throws text away | One question for every unsaved text |
| The bar can never be clicked or take focus | If it took focus, dictated text would go into the bar | It is display only, with no buttons |
| Typing into a named box is checked afterwards | Ultron reads the box to see that the text arrived. If not, it says so and does not press Enter | Some apps hide their text, so it can only say "please check" |
| Unknown buttons ask first. Paying and deleting are refused | A list of bad words can never be complete: "Order now" and "Force push" got through the first version. Now only known harmless names, such as Search, Back or Play, and links to another page are clicked at once | More questions: 24 of 100 clickable things on ten everyday pages, up from 19 |
| A link is judged by its name and by where it leads | Asking before every link would make browsing useless. An address with a word like "checkout" or "delete" in it, or one that downloads a program, asks first | A page can lie about where a link leads |
| Enter asks first, except in plain writing apps and search boxes | Enter can run a command in a code editor or send a message in a chat | One more "yes" in most programs |
| Hands-free asks before every Enter | Anyone in the room can speak | That person can also say "yes" |
| Clicking reads names from Windows, not from a picture | Screen readers use the same information. It takes about 0.1 seconds and needs no extra model | It cannot see things an app does not name, such as text inside a picture or a game |
| It never types into a password box | A misheard password helps nobody, and the text would appear on screen | You type passwords yourself |
| Installers never open by voice | "Uninstall Node.js" is a normal Start menu entry, and opening it starts the uninstaller | You open those yourself |
| One "don't" cancels the whole sentence | Doing nothing is easy to fix. Doing half of a cancelled sentence is not | You may have to repeat yourself |
| Fixed rules first, then a small model that can only point at a known command | The same words always do the same thing, and the model cannot invent an action. It asks before it acts | About 335 MB of memory, and one more "yes" for new wordings |
| The model never sees a sentence with "don't" | It rated "don't lock the computer" 0.91 for locking the computer | Those sentences get no help from the model |
| Block typing, clicking, Enter, pasting and closing in terminals and the Run box | Typed text could run as a command | You can't dictate into a terminal |
| Check the browser by process name, not title | A file called "Brave new world.txt" could fool a title check | New browsers must be added to `config.toml` |
| Log timings, never words | Voice commands can be private | Harder to see what went wrong later |

## Test results

Run on 26 December 2026 on Windows 11, Python 3.11, on the CPU of an i7-12650H laptop.

**A real voice.** I recorded 30 short commands with the laptop's own microphone. At first Ultron understood 19. The fault was not the accent: the speech model needs a short pause after the last word, and letting go of the talk key gave it none. With 0.4 seconds of silence added, it understands 29. The fix was found on these same recordings, so this is not a blind result.

To make it harder, each recording is also replayed with hiss, from far away, faster, slower, cut short and with people talking: 240 tries. Ultron understood 212, and 230 once it could listen a second time. This was also tuned on the same recordings.

**The voice test** turns written sentences into speech with the two Windows voices, then checks that Ultron ends up with exactly the right action. The noisy version adds hiss. **Computer voices are clearer than a real person in a real room, so treat these as upper limits.**

The blind sentences were written by a separate AI agent that had not seen the code. Each set was run once on frozen code, then used for improvements:

| Blind test | Clean: right | Clean: asked first | Noisy: right | Old T07 rules, clean | Acted on ordinary talk |
|---|---|---|---|---|---|
| 1 | 51 of 90 | 8 | 46 of 90 | 6 of 90 | 0 of 60 |
| 2 (after improvements) | 59 of 90 | 6 | 50 of 90 | 4 of 90 | 0 of 60 |
| 3 (with the meaning model) | 54 of 100 | 25 | 49 of 100 | not run | 0 of 100 |
| 4 (with the second listen) | 68 of 100 | 20 | 63 of 100 | not run | 0 of 100 |

- Sets 1 and 2 each have 45 commands and 15 sentences that must do nothing. Sets 3 and 4 have 50 and 25. Set 4 is written the way a Mumbai student might talk. In set 4, one sentence ("no need to take a screenshot") got a question it should not have. That is fixed now. Two voices speak each one.
- **What the meaning model adds:** on blind test 3, the same code understood 67 of 100 commands without it and 79 with it in clean audio (61 and 71 in noise). "Understood" counts the commands where Ultron asked first and had the right idea. The model never turned ordinary talk into an action or a question. It did make one question worse: asked for the date and the battery, Ultron gave only the battery. That is fixed now.
- "Right" means it acted correctly without asking. After blind test 1, I changed the scoring so that "four" equals "4" and a leading "the" is ignored. With the original scoring that first run was 47 clean and 42 noisy. The old rules were scored the original way in test 1.
- The old rules knew far fewer commands, so that column mostly shows how much was missing.
- After later fixes, sets 1, 2 and 3 score 83 of 90, 81 of 90 and 62 of 100 in clean audio, with 5, 6 and 29 more asked first. **Those are not blind results**, because the fixes were made with those sentences in view.
- **Hands-free after other talk, own voice:** in the first live test the name was caught only about half the time. A test built from my recordings gave 15 of 100. After the fixes the same 100 cases give 92, and a harder version with faster, slower and longer talk gives 206 of 240. It woke 0 times in 221 sentences without the name, half of them real commands. All of that uses one recording of the name, so I then recorded 10 new lines and scored them once, without changing any code: all 8 calls were caught and both lines not meant for Ultron were ignored. One of the 8 was read from the wrong line, and Ultron did what was said.
- Hands-free with computer voices: woke for 20 of 20 calls and 0 of 20 other sentences, at two noise levels. This set was used while fixing a bug, so it is not blind.
- **Opening and closing apps by name** (20 commands, two voices): all 40 understood in clean audio and 37 of 40 in noise. The 18 closing commands asked first, as designed. I wrote these sentences myself, so this is not a blind result.
- **Typing into a named box** (16 commands, two voices): 30 of 32 right in clean audio and 24 of 32 in noise. Most misses are a misheard word in the text itself. I wrote these sentences too, and fixed two problems they showed, so this is not a blind result.
- **Clicking and moving around** (27 commands and 7 ordinary sentences, two voices): 54 of 54 commands right in clean audio and 52 of 54 in noise, and 0 of 14 ordinary sentences acted on. I wrote these sentences myself, so this is not a blind result. Numbers from 1 to 42 were heard right 187 of 192 times, and never as another number.
- Loading the full list of installed apps did not change any earlier score.
- These scores were measured while the computer voices still ended with a natural pause. The test now cuts that off, as a talk key does. Blind set 3 keeps its clean score with the fix (62 right) and drops to 28 without it. The noisy practice set fell from 36 to 31 of 38 on this harder test.
- Speech-to-text usually takes 0.25 to 0.45 seconds.

**Unit tests:** 905 passed, and `ruff check .` is clean. They use fake keyboards, microphones and windows. Closing by name was also checked once with real Windows messages on small test windows. Finding and reading text boxes was checked on real Windows text boxes. On 26 December the full chain also ran on real windows: apps opened in front 10 of 10 times, and typing into boxes and searching YouTube in the same tab worked in a real browser. Clicking was tried on a test page in a real browser (26 of 26 checks, about 0.1 seconds each), and in Calculator and File Explorer (7 of 7).

**Speed under stress**, measured on this laptop before and after fixing what the stress tests found:

| | Before | After |
|---|---|---|
| Window in front is frozen | still stuck after 45 s, when I stopped it | says so in 0.3 s |
| "Show numbers" with 1,500 links on screen | 5.4 s | 0.35 s |
| Click on a page with 12,000 links and buttons | 0.72 s | 0.08 s, because it looks while you talk |
| Name is not on the screen, nothing loading | 2.0 s | 0.4 s |
| An app that will not close | 5 s | about 2 s, or at once if it opens a question window |

About 7,500 random and scrambled sentences on a pretend desktop caused no crash. They did find that "Yes" was only checked when it was a real button, so a website's own "Yes" could have confirmed a delete. That is fixed. After 180 rounds of listening, looking and numbering, memory use was flat.

Run it yourself:

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python evaluation\voice_eval.py
.venv\Scripts\python evaluation\wake_eval.py
```

## What works and what doesn't

**Used live with a real microphone (26 December 2026, one speaker)**
- Opening and closing Paint, Calculator, Notepad and Brave by voice, with a spoken "yes" before closing
- Unsaved Notepad text was still there after closing Notepad by voice and opening it again
- Opening YouTube and searching it in the same tab
- Hands-free mode, in practice mode only
- Stopping Ultron with Esc
- Clicking a button by name (27 December). The same try showed that Ultron missed Notepad's save question and lost the first letter in a new window. Both are fixed, but not yet tried again live

**Checked on real windows with recordings or typed commands**
- Typing into named boxes, refusing password boxes, switching between open apps, and scrolling and closing tabs in a browser
- Clicking by name and by number, in a browser, Calculator and File Explorer
- The on-screen bar, the dark screen edge, and typing after a fix for garbled text
- Muting the PC's sound on the real speaker

Most of this has not been tried with a live microphone since it was finished.

**Checked only by automated tests**
- Hands-free mode with `--live`, and reading the screen while you talk with a real key press

**Known limits**
- These still get past the safety check: a button that says it only opens a menu, a list row or a checkbox with an unknown name, and a link whose page does something else than its address says
- A terminal that Ultron does not know still takes typed text, but Enter asks first. The same is true for the terminal inside a code editor, where a paste with several lines could run
- About one in five unseen wordings is still missed or misread, even in clean audio, and about a quarter need a "yes" first
- It mishears some names, such as "GitHub" and "Goa", more often in noise
- Real-voice results so far come from one speaker and 30 short lines
- The fair hands-free test is small: 10 lines from one speaker in one room
- Programs that run as administrator ignore its clicks. That is a Windows rule
- English only. Hindi words mixed into a command usually break it
- No conversation or general questions. It only does what is on its list
- In hands-free mode, anyone in the room can give commands
- Windows only for real actions. Searches and websites need the internet

## How I use AI on this project

AI tools write most of this code, under rules I enforce. [AGENTS.md](AGENTS.md) is the rulebook:

- **Gemini** built the first part (T00 to T07), one small task at a time on its own branch. **Claude** reviewed it.
- **Claude** has written the code from T08 on: the assistant itself, the voice tests and clicking. It also drafted this README.
- **I** choose the tasks, run the live tests on my PC and decide what gets merged.

Tests and lint must pass before a task is pushed, and decisions are written down in `docs/`.

The idea of this project came from [Bol](https://github.com/mehulmpt/bol), a voice assistant for the Mac (MIT licence). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licence

[MIT](LICENSE)
