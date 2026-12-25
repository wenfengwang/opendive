# S2 Task completion: The desktop task suite and OSWorld

[Roadmap](sota-plan.md) · [Closed-loop test bench](../research/explore-h-closed-loop.md) · [S1](bench-s1.md) · [S3](bench-s3.md)

## 1. The suite

S2 runs on the virtual Linux desktop in `server/tools/closed_loop/` (1280x720, Chromium, Mousepad, PCManFM). The user speaks a single request, the server and backend decide which commands to issue, and the client executes them with xdotool. A checker reads the application's own state to determine success or failure without asking a model. As before, `grade.py` uses B(t) (the set of inputs that would advance the task at a given time) to grade individual commands as correct, wrong, late or missed.

- **Size:** 45 task types, each with an English and a Chinese version, for 90 tasks in total (`closed_loop.tasks.S2`). Of these, 16 types are from the original suite (`ORIGINAL`) and 29 are new (`tasks_more.py`).
- **Difficulty levels (`Task.level`):** Single-step `1` (22 tasks), 2–3 steps `2-3` (40), 4 or more steps `4+` (20), and tasks with a time window `timed` (8).
- **Coverage tags (`Task.tags`):** Forms `form`, lists `list`, tables `table`, file manager `files`, text editor `editor`, in-page search and filtering `search`, dialogs and pop-ups `dialog`, settings toggles `settings`, dragging `drag`, scrolling `scroll`, reading on-screen text `read`, clicking an input field before typing `click_type`, drop-down menus `menu`, and time windows `timed`.
- **How to run:** `python -m closed_loop.run --tasks s2 ...` (pass `--backend`, `--turn`, etc. under the same conditions as before). `--tasks headline` still runs the original 32 tasks for comparison with the explore-h and explore-i figures.

### The 29 new task types

| Task | Level | Tags | English request | Chinese request (English gloss) | Page or app |
| --- | --- | --- | --- | --- | --- |
| `signup_form` | 4+ | form, click_type | Sign up with the name Maria and the city Boston, accept the terms and create the account. | Enter Wang Fang as the name and Shanghai as the city, check the box to accept the terms, then create the account. | signup.html |
| `select_country` | 2-3 | form, menu | Set the country to Japan. | Change the country to Japan. | signup.html |
| `radio_shipping` | 1 | form | Choose express shipping. | Select express delivery. | signup.html |
| `wizard_finish` | 4+ | form, click_type, dialog | Set up a workspace called Apollo and finish the setup wizard. | Create a workspace called Apollo and complete the setup wizard. | wizard.html |
| `table_sort` | 1 | table | Sort the table by salary. | Sort the table by salary. | table.html |
| `table_filter` | 2-3 | table, search, click_type | Filter the table to show only the people in Berlin. | Filter the table to show only people in Berlin. | table.html |
| `table_check` | 2-3 | table | Select the rows of Alice and Carol. | Select the rows for Li Na and Chen Jing. | table.html |
| `table_bulk_delete` | 4+ | table, dialog | Select Bob and David and delete them. | Select Wang Qiang and Liu Yang and delete them. | table.html |
| `search_query` | 2-3 | search, click_type | Search for wireless mouse. | Search for “wireless mouse”. | search.html |
| `search_filter` | 2-3 | search | Show only the items that are in stock and under fifty dollars. | Show only items that are in stock and cost less than fifty yuan. | search.html |
| `search_open` | 4+ | search, click_type | Search for laptop and open the second result. | Search for “laptop”, then open the second result. | search.html |
| `dialog_confirm` | 2-3 | dialog, files | Delete the budget file. | Delete the budget spreadsheet file. | dialogs.html |
| `dialog_cookie` | 2-3 | dialog | Subscribe to the newsletter. | Subscribe to this newsletter. | dialogs.html (a cookie banner blocks the page) |
| `dialog_keep` | 1 | dialog, read | Don't throw away my changes, keep editing. | Don't discard my changes. Keep editing. | dialogs.html |
| `toast_undo` | timed | timed, dialog | Undo that. | Undo the last action. | dialogs.html (the “Archived · Undo” toast has 2.5 seconds left when the request ends) |
| `wait_enable` | timed | timed, read | Click Confirm as soon as it turns green. | Click the Confirm button the moment it turns green. | dialogs.html (the button turns green 1.5 seconds after the request ends and expires 2 seconds later; clicking before it turns green counts as failure) |
| `settings_two` | 2-3 | settings | Turn on Bluetooth and turn off the sound. | Turn on Bluetooth, then turn off the sound. | settings.html |
| `settings_volume` | 2-3 | settings, drag | Drag the volume slider all the way to the right. | Drag the volume slider as far right as it will go. | settings.html?volume=1 (drag only; clicking the track doesn't move the slider) |
| `drag_card` | 2-3 | drag | Move the Fix login bug card to Done. | Drag the “Fix login issue” card to “Done”. | drag.html (kanban board) |
| `scroll_find` | 4+ | scroll, read | Open order number 1047. | Open order number 1047. | list.html (60 orders) |
| `scroll_up` | 4+ | scroll | Go back to the top of the page and click Edit profile. | Go back to the very top of the page and click Edit profile. | list.html (starts at the bottom of the page) |
| `read_code` | 2-3 | read, click_type | Type the verification code from the screen into the box and verify it. | Enter the verification code shown on screen into the input field, then verify it. | read.html |
| `read_delayed` | 1 | read, list | Open the details of the order that is delayed. | Open the delayed order's details. | read.html |
| `read_reply` | 2-3 | read, list | Reply to the email from Lisa. | Reply to the email Lisa sent. | read.html |
| `editor_append` | 4+ | editor, click_type | Add a new line that says goodbye at the end of the file and save it. | Start a new line at the end of the file, type “goodbye”, then save. | Mousepad, with one line already in the file |
| `editor_clear` | 2-3 | editor | Delete all the text in the editor and save the file. | Delete all the text in the editor, then save the file. | Mousepad |
| `files_nested` | 2-3 | files | Open the Projects folder, then the 2026 folder inside it. | Open the Projects folder, then open the 2026 folder inside it. | PCManFM |
| `files_rename` | 4+ | files, click_type, dialog | Rename the notes file to todo. | Rename the file “Notes” to “To-do”. | PCManFM (F2 rename dialog) |
| `files_newfolder` | 2-3 | files, click_type, dialog | Create a new folder called Reports. | Create a new folder named “Reports”. | PCManFM (new folder dialog) |

All checkers read application state. For web tasks they read what the page reports (submitted form values, table sort order and selected rows, search terms and filters, dialog outcomes, the cards in each column of the board and the slider value). For Mousepad they read the saved file and the unsaved-changes marker in the window title. For PCManFM they read the window title (current folder) and the directory contents on disk. Only the final state counts. As in the original tasks, reaching the goal and then undoing it counts as failure.

### Test bench self-check (scripted baseline)

The scripted baseline (`--backend scripted`) reads application state directly and issues commands based on B(t) or a plan, with a delay of 0.2 seconds. When nothing is visible, it answers `wait 100` rather than `none` (otherwise the turn would end before the target appeared in tasks with a time window). This shows that every task is feasible on this test bench and that the checkers and scoring work. It says nothing about any model.

| Result | Episodes | Success [95% CI] | Median time to completion |
| --- | --- | --- | --- |
| All | 90 tasks × 2 runs each = 180 | 180/180 = 100% [98%, 100%] | 1.2 seconds |
| English / Chinese | 90 / 90 | 90/90, 90/90 | 1.3 seconds, 1.2 seconds |
| Level `1` / `2-3` / `4+` / `timed` | 44 / 80 / 40 / 16 | All successful | |

Results directory: `<workdir>/bench/res/s2_scripted_v2` (outside the repo). The table was generated by `python -m closed_loop.report DIR`. Of 427 graded commands, 426 were correct and 1 was late (dropped by the freshness gate). None were wrong.

**Test bench defect (fixed):** When xdotool types a character not on the keyboard (a Chinese character), it temporarily maps it to an unused keycode and removes the mapping immediately after the keystroke. Chrome sometimes reads the key only after the mapping is gone, losing the character, most often the last one. Before the fix, the same full scripted baseline scored 175/180. All 5 failures were due to dropped Chinese characters (5 of 22 episodes involving Chinese text entry). The executor now uses xmodmap to bind these characters to free keycodes before typing and leaves the bindings in place until the next call (`executor.text_steps`). **This defect also affected the earlier Chinese closed-loop results in explore-h and explore-i.** We haven't rerun them to measure how much of the gap between Chinese and English it explains.

### Limitations

- **B(t) is broad in desktop apps.** The test bench can't see unsaved text or the cursor in Mousepad, the selected icon in PCManFM or the text in a dialog's input field. For these tasks B(t) is a broad set of inputs that could plausibly advance the task at that point. Individual commands therefore get graded leniently (for example, a single click on a folder icon always counts as correct even if opening it takes a double-click). This doesn't affect success or failure, which the checker determines. The scripted baseline follows the fixed steps in `Task.plan` for these tasks.
- **Dragging needs prompt support.** The command language now includes `drag X,Y` (press) and `release` (let go), with `move X,Y` in between. The executor implements them the same way as the macOS client. But the existing prompts (`TURN_PROMPT`, `prompt_wait.txt`) don't teach either new command. We expect the default backend to fail on `drag_card` and `settings_volume`. That's a gap in the default approach itself, not a test bench problem.
- **Time windows and turn-based backends.** Once the backend answers `none`, the turn ends and later screen changes won't trigger the model again. For `wait_enable`, the model has to answer with something like `wait` first and look again. That's precisely the behavior we're measuring.
- **The pages were built for testing.** The elements are large and have text labels. We don't cover the density, load times, ads or pop-ups of real sites. Chinese tasks use a Chinese UI and Piper-synthesized speech, with no noise.
- **Difficulty labels count steps on the shortest action path** (for example, `read_code` has three steps: click the input field, type, click Verify). A model taking another path (shortcuts, Enter) may use a different number of steps.

## 2. Can we use OSWorld?

### What it is (official pages, consulted 2026-12-18)

| | OSWorld (1.0, including OSWorld-Verified) | OSWorld 2.0 / 2.1 |
| --- | --- | --- |
| Tasks | 369 Ubuntu tasks, or 361 excluding the 8 that require manual Google Drive setup (both are official protocols; specify which one was used). Another 43 tasks run on Windows. | 108 long tasks, 31 custom-built websites, 7 professional domains. Median human completion time is about 1.6 hours; 69.6% of tasks take over 1 hour. |
| Applications | Real desktop and web apps, file I/O and workflows across apps (Chrome, LibreOffice, GIMP, Thunderbird, VS Code, VLC, etc.; see the paper) | Expense portals, email, banking, chat, FreeCAD, spreadsheets, documents and more, with image, video, audio and CAD assets |
| Scoring | Each task has an executable checker that reads the final state (134 distinct checking functions in all). Scores are 0 or 1, with fuzzy scores from 0–1 on some tasks. Errors or missing results score 0. | Binary completion within 500 steps, plus partial credit (27.25 checkpoints per task on average) and a safety report |
| What Verified changed | 2025-07-28: addressed about 300 reports from the community, mostly by changing checkers (website changes, anti-bot measures, time sensitivity, ambiguous instructions, scoring tolerances, system stability). For leaderboard entries the maintainers must run your agent. | 2.1 (2026-09-16) is a bug-fix release that pins the versions of tasks, assets, websites and images. OpenAI used 2.1 for its SkyDive comparison. |
| Runtime | VMs via VMware, VirtualBox, Docker (QEMU inside a container; **a host with KVM is recommended**), AWS (up to 50 parallel environments, finishing “within an hour”), etc. The image shrank from 50 GB to 25 GB. Docker can run 8 to 16 environments on one machine. | Docker image `xlangai/v2-image@osworld-v2.1` or an AWS image (1920x1080). **You have to host the simulated websites and GitLab yourself.** Tasks and assets are in a Hugging Face dataset that requires an access request. Python 3.12. |
| Agent interface | Each step supplies a screenshot (optionally an accessibility tree too). The agent returns pyautogui code. A runtime parameter sets the step limit (15 in the example). | Agents implement an interface with reference implementations for Claude, GPT and Qwen. Qwen uses an OpenAI-compatible API. |
| License | Apache-2.0 | Apache-2.0 |

### How it differs from our test bench

| | Our test bench | OSWorld |
| --- | --- | --- |
| Interaction | Continuous video (15 fps) and speech. Commands travel over WebRTC and execute on the client, with a freshness gate. | Turn-based: screenshot, action, another screenshot. Instructions are text. |
| Scoring | Final state plus correct, wrong, late or missed commands, with timing | Final state only, regardless of time |
| Tasks | Short tasks (1 to 6 steps) on pages built for testing | Long tasks in real apps (about 15 to 50 steps in 1.0, over 250 steps on average in 2.x) |
| Screen | 1280x720 | Depends on VM configuration in 1.0; 1920x1080 on the 2.1 AWS image |
| Languages | English, Chinese | English |

### Can we run it locally?

Not in practice. This machine is a cloud host without nested virtualization: no `vmx`/`svm` in `/proc/cpuinfo` and no `/dev/kvm`. Docker would fall back to pure software emulation in QEMU, making even one Ubuntu desktop VM unusably slow. Disk space is sufficient (219 GB free, 25 GB image).

### Conclusion: Viable as an external baseline, with a two-step integration

1. **First, integrate the turn-based OSWorld-Verified (1.0) setup (about 2 to 3 person-days).** Run 4 to 8 Docker environments on a CPU machine with nested virtualization enabled. Use the official Qwen reference agent and connect it via an OpenAI-compatible API to vLLM on the GPU machine (Qwen3-Omni, the same model as in S2). Start with a subset that requires neither a Google account nor a proxy (for example, 10 to 20 tasks each from os, chrome, vs_code and libreoffice, about 50 tasks in all). This gives us the reference needed for S2's G3 target on the roadmap: the same open-source model's turn-based score and elapsed time.
2. **Then integrate the full-duplex stack with OSWorld (about 5 to 8 person-days).** Write an OSWorld agent adapter that streams VM screenshots to our server as fixed-frame-rate video, reads the task text aloud with Piper, translates the `computer.*` commands from the server into pyautogui actions, executes them in the VM and reports the results. That lets us compare turn-based and full-duplex success rates and elapsed times on the same tasks, corresponding to SkyDive's “about 2 minutes per task” on OSWorld 2.1.
3. **Defer OSWorld 2.x.** We'd have to host 31 sites and GitLab and apply for dataset access. Even humans take 1.6 hours per task, and turn-based scores for open-source models at this stage are too low to measure the differences we care about. Revisit after P2.

**Open questions:**
- Can we enable nested virtualization on the GPU machine types we use on GCP? GCP supports it only on some Intel machine types. If not, run the environments on a separate CPU machine and keep the model on the GPU machine.
- The official Qwen reference implementation's prompt and action format were written for the Qwen-VL family. Can Qwen3-Omni use them as is, and if not, how much needs to change?
- Only a trial run will tell us the memory needed per environment (the official materials mention only AWS t3.medium and t3.large, about 4 to 8 GB) and the actual time per task.
- OSWorld's web tasks require access to external sites, which conflicts with the “no network access except for official documentation” rule. The owner needs to decide.

### First turn-based run, incomplete (December 18, 2026)

Qwen3.8-27B-FP8 worked through a fixed set of 50 OSWorld-Verified tasks turn by turn, from text instructions and screenshots, with thinking off and at most 50 model calls per task. The raw records are kept outside the repository. We went through them again on December 19:

- **Score.** 25 tasks got full marks, 9 got zero, 1 ended in an error without a score, and 15 (10 Writer, 5 Calc) have no end record. By application: os 7/10, chrome 6/10, vs_code 7/10, calc 5/5. The first count gave 25/35 = 71% [55%, 84%]. With 15 of the 50 tasks missing, that can't stand as a complete score across the five applications.
- **Not comparable with one action per screen.** The 50-step limit counted model calls. In 21 tasks at least one reply held several actions. In 6 tasks the model used more than 50 actions, and 4 of those got full marks. The agent could also keep several screenshots, and the report recorded terminal use.
- **Action types in the 25 full-mark runs.** Leaving out waits and end markers, clicks and scrolling cover 1 run and clicks and typing cover 2. Clicks, scrolling, typing, single keys and key combinations cover 14, or 7 if each model call may hold only one action. This describes the routes the model took and isn't an upper bound on success. We didn't check the specific keys and text.
- **Speed.** The median step took 45.8 seconds with 8 to 11 environments sharing one GPU. The prefix cache hit rate was 4%.
- **Which tasks could run offline.** Judging only by setup and scoring files, one Writer task and one VS Code settings task are the first to verify. Another 16 office tasks need their cloud file references and score postprocessing checked. The other 32 are outside that candidate set.
