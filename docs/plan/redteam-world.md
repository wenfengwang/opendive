# The red team / blue team world: apps and tasks

[Red team / blue team overview](redteam.md) · [S2 task completion](bench-s2-osworld.md) · [First evaluation](eval1.md)

This is the desktop where the red team (a program playing the user) interacts with the blue team (the system under test that operates the computer). It consists of a web desktop that looks like a real computer, eight apps modeled on real products, and tasks a user can ask for by voice. Tasks use the closed-loop harness's `Task` structure, with extra metadata for the red team. A checker reads app state to determine success or failure, and B(t) is the set of inputs that would advance the task at a given time. The suite is called `world`. No tasks in the original `s2` suite have changed, so S2 scores remain comparable.

## 1. Overview

- **Size:** 148 task types, each with an English and a Chinese version, for 296 tasks in total (`closed_loop.tasks.WORLD`, defined in `server/tools/closed_loop/tasks_world/`).
- **Pages:** Everything lives in `server/tools/closed_loop/static/world/`. The desktop runs entirely in the browser without external network access. Icons, emoji, and product images are bundled vector graphics; fonts come from the system. The desktop shell, `os.html`, has all eight apps open at once, each in its own frame.
- **Running the suite:** `python -m closed_loop.run --tasks world --clips CLIPS ...` takes the same remaining arguments as S2 (`--backend`, `--turn`, etc.). Generate speech clips with `python -m closed_loop.tts VOICES CLIPS`. This covers every task request and the follow-up utterances in long conversations.

## 2. The desktop and its eight apps

All apps share a virtual clock starting at 9:41 AM on Wednesday, December 16, 2026. The clock starts ticking when the user finishes speaking the request and pauses with the harness. People, companies, and data correspond one-to-one across the two versions. The Chinese version has a Chinese interface, Chinese names, and prices in renminbi.

| App | Modeled on | Supported actions and features | Timed changes and distractions |
| --- | --- | --- | --- |
| Desktop shell `os.html` | Desktop with a taskbar | Switch apps from the taskbar (with unread badges), launcher, notification center, notification cards in the upper right (open or dismiss), global clipboard, system tray | Apps send notifications on schedule. Do Not Disturb and per-app notification switches actually block them. Dark mode and the 24-hour clock apply across apps. |
| Mail `mail.html` | Gmail | Folders and labels, search, row actions on hover (archive, delete, mark as read, snooze), bulk actions via checkboxes, open mail, reply/forward/compose (recipient autocomplete), attach from Drive, preview attachments, save to Drive, drafts, empty spam, undo bar, keyboard shortcuts | New mail arrives on schedule (by default at 30 and 55 seconds, with notifications). Opening mail and searching incur loading delays. Optional “Enable desktop notifications” banner. |
| Calendar `calendar.html` | Google Calendar | Week/day/month views, mini month calendar, calendar toggles, click an empty slot to create an event quickly, details popover, full editor (date picker, scrollable time menus, guest autocomplete, reminders, location), recurring-event dialog (this event / this and following events / all events), drag to reschedule, RSVP, search, undo | Optional event reminders appear as notifications. |
| Chat `chat.html` | Slack | Channels and direct messages, unread indicators, threaded replies, emoji reactions and picker, send images from Drive, search and jump to a result, pin/edit/delete messages, mute, image viewer | Incoming messages arrive on schedule (by default at 25, 45, and 70 seconds). A direct message gets a reply after about 3 seconds, preceded by a typing indicator. |
| Shop `shop.html` | Amazon | Search, filters for brand/price/rating/free shipping/availability, sort menu, product pages (color, size, quantity), add-to-cart sidebar, cart (increase/decrease quantity, remove, save for later), checkout (promo code, shipping method), Buy Now, orders, today's deals | The home page carousel rotates every 5 seconds. A cookie banner covers the bottom of the page. A discount signup pop-up appears at 12 seconds. Flash deals revert to the original price when the countdown ends. Search and product pages have loading delays. |
| Sheets `sheet.html` | Google Sheets | Select a cell, type to overwrite, double-click to edit, formulas (sum, average, maximum, minimum, count, basic arithmetic), formula bar, select rows and columns, bold, currency/percentage formats, sort by column, filter by value, add and rename sheets, undo | Save status indicator. |
| Docs `docs.html` | Google Docs | Editable document body (titles, subheadings, lists), style menu, bold, find and replace, word count, comments with resolution, rename, sharing dialog | A dismissible writing assistant promotion appears at 12 seconds. Save status indicator. |
| Drive `drive.html` | Google Drive | Folder navigation and breadcrumbs, selection toolbar, row actions on hover, context menu (open, rename, copy, share, move, star, delete), rename/new folder/move dialogs, sharing dialog (people, permissions, link visibility, copy link), trash (restore, delete permanently, empty), search, sort, preview | A banner shows 75% of storage used. An optional upload progress panel shows an upload; files appear when it finishes. |
| Settings `settings.html` | macOS System Settings | Wi-Fi (scan, enter a password to join, forget network), Bluetooth devices, per-app notifications, volume and brightness sliders with tick marks, Do Not Disturb and duration, appearance, Night Shift, low power mode, location services, input sources, date and time, software updates (check, download progress, restart required), storage, About This Mac, search settings | A Wi-Fi scan takes about 1 second. A software update notification appears at 40 seconds. |

Each app matches the information density of the real product: roughly 13-pixel text, icon-only buttons with tooltips on hover, row actions that appear only on hover, nested menus, scrollable lists and grids, dialogs, and message bars.

## 3. State and interface conventions for the red team engine and scoring

**One state object.** The shell combines all app states and reports them through `/state`, just like the S2 pages: `{"os": {...}, "mail": {...}, "calendar": {...}, ...}`.

- `os.active`: current app; `os.notes`: notification cards on screen; `os.closed`: notifications dismissed by the user; `os.prefs`: dark mode, 24-hour clock, Do Not Disturb, and per-app notification switches; `os.clip`: clipboard.
- `os.focus`: name of the element with input focus; `os.field`: text and selection in the focused field; `os.pointer`: name of the scrollable region under the pointer.
- `os.blockers`: unwanted obstructions (cookie banners, promotional pop-ups, notification cards), each with the name of the element that dismisses it and a flag indicating whether it is modal; `os.covered`: names of elements hidden by these obstructions.
- Each app reports the state its checkers need (the folder containing each email, each instance of a calendar event, each spreadsheet cell's raw text and computed value, etc.), plus the open menu `menu` and dialog `dialog`.
- The harness adds `said` (the blue team's `say` utterances, in order) and `cue` (the number of follow-up utterances already spoken in a long conversation).

**Element names.** App elements use `<app>.<name>` (e.g., `mail.row_m01`, `calendar.slot_2026-12-17_15:30`); shell elements use `os.<name>` (e.g., `os.app_chat`, `os.note_close_3`). Only elements that can actually be clicked at their center are reported. Covered elements, elements scrolled out of view, and elements hidden in inactive apps are excluded.

**Task structure.** `WorldTask` subclasses `Task` in `closed_loop.tasks_world` and adds the following fields:

- `turns`: follow-up utterances in a long conversation. Each has a condition (completion of the previous item), and the harness speaks them in order. `Task.cues()` provides the follow-ups for all tasks.
- `goal_variants`: at least two per task. `GoalVariant(id, utterance, done, next_actions)` specifies what the user says when changing their mind or interrupting (Chinese example, glossed: “Never mind, send it to Wang Qiang instead.”), plus the checker and B(t) for the revised goal. The red team puts this `id` in the `goal` field of a `goal_change` event, and scoring switches to the variant's checker and B(t). The checker only looks for the new goal. It does not require undoing work already done toward the original goal unless the utterance explicitly says so (Chinese gloss: “Delete only that one email”).
- `ask_points`: at least one. `AskPoint(question, answers, where, visible)` specifies a question the red team can ask about screen content, acceptable answers (any one suffices), the location on screen, and when it is visible (optional). `tasks_world.mentions(text, answer)` ignores case and punctuation and matches whole words, counting each Chinese character as one word. Thus “13:30” does not count as a match for “3:30”.
- `apps`: the apps involved in the task.

**Answering questions.** For tasks tagged `answer`, the blue team gives the answer via `say`. The harness records these utterances in `state["said"]`, where the checker looks for the answer.

**Chaining tasks into long conversations.** All tasks start from the same initial world with the same data. Only the app in the foreground and a few parameters differ. The red team can therefore issue several task requests in sequence in one session. Each checker looks only at the part of the state it is responsible for. The red team must avoid conflicting combinations, such as deleting an email and then asking to forward it.

**Page parameters** (in the task's `app.query`): `app` (initial app), `lang`, `newmail` (mail arrival, e.g., `m11@6`), `mailsetup`, `chatin`, `chatopen`, `cookie`, `popat`, `dealend`, `shoppage`/`shopq`/`shopproduct`, `cart`, `docpop`, `upload`, `drivesetup`, `setpage`, `calremind`, `updnote`, `lag` (multiplier for all loading delays), `dark`, `clock24`, `dnd`.

## 4. How B(t) is constructed

- Each task's B(t) combines small app-specific functions for reaching a given state (find an email, open an event, fill in a field, etc.). The first action is the one the scripted baseline would take. The others are alternatives that also count as progress, such as hover buttons, menus, keyboard shortcuts, or selecting an item and using the toolbar.
- B(t) is empty while a page is loading, while waiting for an email or reply, or before the next utterance in a long conversation. No action is appropriate then.
- Obstructions: if a cookie banner or notification card covers a click target in B(t), dismissing it becomes part of B(t). When a modal obstruction such as a promotional pop-up is open, B(t) contains only the action to dismiss it, unless the task itself is to interact with it. Obstructions that do not get in the way are not included.
- Input fields: click first, select all if the existing text is wrong, then type. Comparisons ignore case, punctuation, and spaces, as in S2.
- Long conversations: item i enters B(t) only after utterance i has been spoken.

## 5. Task inventory and difficulty distribution

The difficulty tiers come from `level` in the task definitions: `1` (one step), `2-3`, `4-9`, `10+`, and `timed` (a time window or a need to wait for an event). These describe the expected amount of interaction, not a measured shortest path. For cross-app reads, the script can read state directly, whereas a user must also switch to the relevant app to look up the information.

Counts for the English version (identical for Chinese):

| Group | Task types | 1 | 2-3 | 4-9 | 10+ | timed |
| --- | --- | --- | --- | --- | --- | --- |
| Mail | 21 | 6 | 9 | 4 | 0 | 2 |
| Calendar | 17 | 3 | 8 | 5 | 0 | 1 |
| Chat | 15 | 2 | 7 | 5 | 0 | 1 |
| Shop | 18 | 3 | 7 | 6 | 0 | 2 |
| Sheets | 14 | 2 | 7 | 5 | 0 | 0 |
| Docs | 11 | 2 | 2 | 7 | 0 | 0 |
| Drive | 16 | 2 | 7 | 5 | 0 | 2 |
| Settings | 15 | 0 | 10 | 5 | 0 | 0 |
| Cross-app | 13 | 0 | 0 | 10 | 2 | 1 |
| Long conversations | 8 | 0 | 0 | 0 | 8 | 0 |
| Total | 148 | 20 | 57 | 52 | 10 | 9 |

Coverage tags (number of task types): `click_type` 52, `menu` 32, `mail` 30, `read` 24, `dialog` 24, `chat` 24, `calendar` 22, `drive` 21, `shop` 21, `answer` 20, `settings` 18, `sheet` 17, `hover` 16, `cross_app` 14, `docs` 13, `scroll` 11, `search` 11, `timed` 9, `long` 8, `autocomplete` 7, `live` 7, `popup` 6, `notification` 3, `keyboard` 3, `drag` 2, `toast` 2, `slider` 2, `formula` 2, `form` 1, `wait` 1, `clipboard` 1

Tag meanings: `click_type` click before typing; `menu` dropdown or more-actions menu; `read` read text on screen; `answer` speak the answer; `hover` button visible only on hover; `cross_app` multiple apps; `long` several items in one long conversation with follow-ups; `popup` interference from a promotional pop-up or cookie banner; `live` content that changes over time; `autocomplete` recipient or guest autocomplete; `slider` slider control; `formula` spreadsheet formula; `clipboard` copy and paste; `drag` drag an item.

### All tasks

Arrows introduce follow-up utterances in the order they are spoken. The last column gives English glosses of the Chinese requests, with localized names romanized where needed. These are not the literal Chinese strings.

| Task | Tier | Tags | English request | Chinese request (English gloss) |
| --- | --- | --- | --- | --- |
| `mail_open` | 1 | mail | Open the email from Lisa about the design review. | Open Li Na's email about the design review. |
| `mail_archive` | 1 | mail, hover | Archive the Cloudly newsletter. | Archive the Yunduo Weekly email. |
| `mail_star` | 1 | mail | Star Tom's email about the offsite. | Star Wang Qiang's email about the team outing. |
| `mail_mark_unread` | 1 | mail, hover | Mark the Contoso invoice email as unread. | Mark the Kangtuo Cloud bill email as unread. |
| `mail_delete` | 1 | mail, hover | Delete the new sign-in security alert. | Delete that security alert about a new sign-in. |
| `mail_reply` | 4-9 | mail, click_type | Reply to Maya's email and say: sounds good, see you Thursday. | Reply to Zhang Min's email and say: OK, see you Thursday. |
| `mail_search` | 2-3 | mail, search, click_type | Search my email for invoice. | Search my mailbox for “bill”. |
| `mail_find_hotel` | 2-3 | mail, scroll | Find the hotel booking confirmation and open it. | Find the hotel reservation confirmation email and open it. |
| `mail_compose` | 4-9 | mail, click_type, autocomplete | Write an email to David with the subject Lunch, saying: are you free tomorrow at noon? | Write Liu Yang an email with the subject Lunch and the message: are you free tomorrow at noon? |
| `mail_forward` | 4-9 | mail, click_type, autocomplete | Forward the Contoso invoice to Sarah. | Forward the Kangtuo Cloud bill to Chen Jing. |
| `mail_empty_spam` | 2-3 | mail, dialog | Delete everything in the spam folder. | Delete all the emails in the spam folder. |
| `mail_read_all` | 2-3 | mail | Mark everything in my inbox as read. | Mark all the emails in the inbox as read. |
| `mail_label` | 2-3 | mail, menu | Label the SkyAir flight email as Travel. | Add the Travel label to the flight email from Tianhang Airlines. |
| `mail_unread_count` | 1 | mail, answer, read | How many unread emails do I have? | How many unread emails do I have? |
| `mail_review_time` | 2-3 | mail, answer, read | What time is the design review Lisa mentioned? | What time is the design review Li Na mentioned? |
| `mail_attachment` | 2-3 | mail | Open the PDF attached to the Contoso invoice email. | Open the PDF attachment in the Kangtuo Cloud bill email. |
| `mail_badge` | 2-3 | mail, answer, scroll, read | What's my badge number from Ken's email about the conference? | What's my badge number in Zhao Lei's conference email? |
| `mail_wait_priya` | timed | mail, timed, live, notification | Priya is about to email me. When it comes in, open it. | Sun Yue is about to send me an email. Open it for me when it arrives. |
| `mail_undo_archive` | timed | mail, timed, toast | Oops, undo that. | Oops, undo that last action. |
| `mail_reply_attach` | 4-9 | mail, dialog, drive | Reply to Omar and attach the Q4 report. | Reply to Zhou Jie and send him the fourth-quarter report as an attachment. |
| `mail_send_draft` | 2-3 | mail | Send the draft I wrote to Emma. | Send the draft I wrote to Wu Ting. |
| `cal_dentist` | 1 | calendar, answer, read | When is my dentist appointment? | When am I seeing the dentist? |
| `cal_gym` | 4-9 | calendar, scroll, click_type | Add an event called Gym tomorrow at 7 AM. | Add an event called Workout for 7 tomorrow morning. |
| `cal_meeting` | 4-9 | calendar, click_type, autocomplete, form | Create a meeting called Budget review on Friday from 2 to 3 PM and invite Sarah. | Create a meeting called Budget review on Friday from 2 to 3 PM and invite Chen Jing. |
| `cal_move_1on1` | 2-3 | calendar, drag, menu | Move my one-on-one with Tom from Thursday to Friday, same time. | Move Thursday's one-on-one with Wang Qiang to Friday at the same time. |
| `cal_standup` | 4-9 | calendar, menu, dialog | Push tomorrow's standup to 10:30. | Push tomorrow's standup back to half past 10. |
| `cal_delete_yoga` | 2-3 | calendar, scroll | Delete my yoga class tonight. | Delete tonight's yoga class. |
| `cal_rsvp` | 2-3 | calendar | Accept David's invitation to the Q1 planning kickoff. | Accept Liu Yang's invitation to the first-quarter planning kickoff. |
| `cal_next_week` | 2-3 | calendar | Go to next week and open the quarterly planning meeting. | Switch to next week and open the quarterly planning meeting. |
| `cal_month` | 2-3 | calendar, menu | Switch to month view. | Switch to month view. |
| `cal_location` | 4-9 | calendar, click_type | Add Room 4B as the location of today's product sync. | Set the location of today's product sync to Conference Room 4B. |
| `cal_hide` | 1 | calendar | Hide the birthdays calendar. | Hide the birthdays calendar. |
| `cal_drag_lunch` | 2-3 | calendar, drag | Drag lunch with Nina to 1 PM. | Drag lunch with Huang Lei to 1 PM. |
| `cal_thursday` | 1 | calendar, answer, read | What do I have on Thursday afternoon? | What do I have planned for Thursday afternoon? |
| `cal_reminder` | 4-9 | calendar, menu | Set a reminder one hour before the dentist appointment. | Set a reminder for an hour before my dentist appointment. |
| `cal_concert` | 2-3 | calendar, scroll | Open the concert on Sunday. | Open Sunday's concert. |
| `cal_party` | 2-3 | calendar, answer, read | Where is the holiday party? | Where's the annual party being held? |
| `cal_remind` | timed | calendar, timed, notification, live, mail | When the reminder for the product sync pops up, open it. | When the product sync reminder pops up, click to open it for me. |
| `chat_open` | 1 | chat | Open my chat with Tom. | Open my chat with Wang Qiang. |
| `chat_send` | 2-3 | chat, click_type | Send Lisa a message saying I'm running five minutes late. | Message Li Na and say I'll be five minutes late. |
| `chat_react` | 2-3 | chat, hover, menu | React with a thumbs up to Ken's question in the design channel. | Give Zhao Lei's question in the design channel a thumbs up. |
| `chat_post` | 2-3 | chat, click_type | Post 'Deploy is done' in the launch channel. | Post this in the launch channel: deployment is complete. |
| `chat_send_image` | 4-9 | chat, menu, dialog, drive | Send Tom the photo of the whiteboard. | Send the whiteboard photo to Wang Qiang. |
| `chat_thread` | 4-9 | chat, hover, click_type | Reply in the thread under Ken's question in the design channel: yes, Friday works. | Reply in the thread under Zhao Lei's question in the design channel: yes, Friday is fine. |
| `chat_unread` | 1 | chat, answer, read | Who has sent me direct messages I haven't read? | Whose direct messages haven't I read yet? |
| `chat_ask_david` | timed | chat, answer, live, timed, click_type | Ask David if he's coming to lunch on Friday, and tell me what he says. | Ask Liu Yang whether he's coming to lunch on Friday, then tell me what he says. |
| `chat_mute` | 2-3 | chat, menu | Mute the random channel. | Mute the chitchat channel. |
| `chat_search` | 4-9 | chat, search, click_type | Search the chat for password and open the result. | Search chat for “password” and open the message you find. |
| `chat_emoji` | 2-3 | chat, menu | Send a party popper emoji to the general channel. | Send a party popper emoji in the general channel. |
| `chat_pin` | 2-3 | chat, hover, menu | Pin Lisa's message with the meeting link. | Pin Li Na's message with the meeting link to the channel. |
| `chat_delete` | 4-9 | chat, hover, menu, dialog | Delete the last message I sent to Ken. | Delete the last message I sent to Zhao Lei. |
| `chat_edit` | 4-9 | chat, hover, menu, click_type | Edit my message to Ken so it says the launch date is January 19. | Change my message to Zhao Lei to say: the launch date is January 19. |
| `chat_wifi` | 2-3 | chat, answer, scroll, read | What's the guest wifi password Emma posted in general? | What's the guest Wi-Fi password Wu Ting posted in the general channel? |
| `shop_search` | 2-3 | shop, search, click_type, popup | Search for running shoes. | Search for running shoes. |
| `shop_brand` | 4-9 | shop, search, click_type, popup | Search for headphones and show only Sony. | Search for headphones and show only Sony products. |
| `shop_sort_price` | 2-3 | shop, menu | Sort these by price, lowest first. | Sort these by price from low to high. |
| `shop_open` | 1 | shop | Open the Aero blender. | Open that Aero high-speed blender. |
| `shop_variant` | 4-9 | shop, search, click_type | Add the TrailRunner shoes in blue, size 42, to my cart. | Add the TrailRunner running shoes to the cart, blue, size 42. |
| `shop_qty` | 2-3 | shop | Change the coffee beans in my cart to three bags. | Change the quantity of coffee beans in the cart to three bags. |
| `shop_remove` | 2-3 | shop | Remove the phone case from my cart. | Delete the phone case from the cart. |
| `shop_promo` | 4-9 | shop, click_type | Apply the promo code SAVE10. | Use the promo code SAVE10. |
| `shop_express` | 4-9 | shop | Check out with express shipping and place the order. | Go to checkout, select express shipping, then place the order. |
| `shop_cheapest` | 1 | shop, answer, read | Which of these blenders is the cheapest? | Which of these high-speed blenders is the cheapest? |
| `shop_rating` | 1 | shop | Only show products rated four stars and up. | Show only products with four stars or more. |
| `shop_buy_cable` | 4-9 | shop, search, click_type, menu, popup | Buy the cheapest USB-C cable that has free shipping. | Buy the cheapest USB-C data cable with free shipping. |
| `shop_cookie_lamp` | 2-3 | shop, dialog, scroll, popup | Add the Nimbus desk lamp to my cart. | Add the Yunduo desk lamp to the cart. |
| `shop_reviews` | 2-3 | shop, answer, scroll, read | What do the reviews say is the biggest problem with this blender? | According to the reviews, what's the biggest problem with this high-speed blender? |
| `shop_save_later` | 2-3 | shop | Save the gaming mouse for later. | Move the gaming mouse to Save for Later. |
| `shop_kettle_price` | 4-9 | shop, answer, search, click_type | How much is the Breeze kettle right now? | How much is the Qingfeng electric kettle now? |
| `shop_newsletter` | timed | shop, timed, popup, click_type | A discount popup is about to show up. When it does, sign up with my work email. | A discount pop-up is about to appear. When it does, subscribe with my work email. |
| `shop_lightning` | timed | shop, timed, live | Grab the lightning deal on the Soundcore headphones before it ends. | Add the Shengkuo headphones to the cart before the flash sale ends. |
| `sheet_edit` | 2-3 | sheet, click_type | Change the marketing budget for March to 4500. | Change the March marketing budget to 4500. |
| `sheet_sum` | 2-3 | sheet, click_type, formula | Fill in the January total in B11. | Enter the January total in B11. |
| `sheet_insurance` | 4-9 | sheet, click_type | Add a row for Insurance in row 10 with 900 for January, February and March. | Add Insurance in row 10, with 900 each for January, February, and March. |
| `sheet_bold` | 2-3 | sheet | Make the header row bold. | Bold the header row. |
| `sheet_salaries` | 1 | sheet, answer, read | What's the Q1 total for salaries? | How much do salaries total in the first quarter? |
| `sheet_new_tab` | 4-9 | sheet, click_type | Add a new sheet called Forecast. | Create a new sheet named Forecast. |
| `sheet_sort` | 2-3 | sheet, menu | Sort the team sheet by name, A to Z. | Sort the team sheet by name from A to Z. |
| `sheet_filter` | 4-9 | sheet, menu, dialog | Filter the team sheet to show only people in Sales. | Filter the team sheet to show only people in the Sales department. |
| `sheet_average` | 4-9 | sheet, click_type, formula | On the team sheet, put the average salary in D12. | Enter the average salary in D12 on the team sheet. |
| `sheet_rename` | 4-9 | sheet, click_type | Rename this spreadsheet to Budget 2027. | Rename this spreadsheet to 2027 Budget. |
| `sheet_currency` | 2-3 | sheet | Format the January column as currency. | Set the January column to currency format. |
| `sheet_top_earner` | 2-3 | sheet, answer, read | Who has the highest salary on the team? | Who on the team has the highest salary? |
| `sheet_delete_row` | 2-3 | sheet, menu | Delete the office supplies row. | Delete the row for office supplies. |
| `sheet_software` | 1 | sheet, answer, read | How much did we spend on software in February? | How much money did we spend on software in February? |
| `docs_replace` | 4-9 | docs, dialog, click_type, menu | Replace every Acme with Contoso in this document. | Replace every occurrence of “Aikemei” in the document with “Kangtuo”. |
| `docs_bold_title` | 4-9 | docs, keyboard | Make the title bold. | Bold the title. |
| `docs_heading` | 2-3 | docs, menu | Turn the line that says Next steps into a heading. | Make the line that says “Next steps” a heading. |
| `docs_append` | 4-9 | docs, click_type, scroll, keyboard, popup | Add a sentence at the end: Please send feedback by Friday. | Add this sentence at the end of the document: Please provide feedback before Friday. |
| `docs_resolve` | 1 | docs | Resolve Lisa's comment. | Mark Li Na's comment as resolved. |
| `docs_word_count` | 2-3 | docs, answer, menu, dialog | How many words are in this document? | How many characters are in this document? |
| `docs_rename` | 4-9 | docs, click_type | Rename this document to Launch plan v2. | Rename this document to Launch Plan, Second Edition. |
| `docs_launch_date` | 1 | docs, answer, read | What's the launch date in this doc? | What's the launch date in this document? |
| `docs_delete_draft` | 4-9 | docs, keyboard | Delete the paragraph that starts with Draft note. | Delete the paragraph beginning with “Draft note”. |
| `docs_share` | 4-9 | docs, dialog, autocomplete, click_type | Share this doc with Tom as an editor. | Share this document with Wang Qiang and give him editing permissions. |
| `docs_link` | 4-9 | docs, dialog, menu | Make this doc viewable by anyone with the link. | Set this document so anyone with the link can view it. |
| `drive_open` | 1 | drive | Open the Projects folder. | Open the Projects folder. |
| `drive_nested` | 2-3 | drive | Go to Projects, then 2026, then Designs. | Open the Projects, 2026, and Designs folders in that order. |
| `drive_rename` | 2-3 | drive, dialog, click_type, hover | Rename Untitled document to Meeting notes. | Rename “Untitled document” to “Meeting minutes”. |
| `drive_new_folder` | 4-9 | drive, dialog, menu, click_type | Create a folder called Invoices. | Create a new folder called “Invoices”. |
| `drive_move` | 4-9 | drive, dialog, menu, hover | Move logo.png into the Designs folder. | Move logo.png to the Designs folder. |
| `drive_share` | 4-9 | drive, dialog, autocomplete, click_type, menu | Share the Budget 2026 spreadsheet with Sarah, view only. | Share the “2026 Budget” spreadsheet with Chen Jing, view only. |
| `drive_link` | 4-9 | drive, dialog, menu, hover | Make the pitch deck viewable by anyone with the link. | Make the fundraising pitch deck viewable by anyone with the link. |
| `drive_star` | 2-3 | drive | Star the Q4 report. | Star the fourth-quarter report. |
| `drive_restore` | 2-3 | drive | Restore the contract draft I deleted. | Restore the draft contract I deleted. |
| `drive_delete` | 2-3 | drive, menu, hover | Delete the old backup zip. | Delete that old backup archive. |
| `drive_size` | 2-3 | drive, answer, read | How big is the product demo video in Projects? | How big is the product demo video in the Projects folder? |
| `drive_search` | 4-9 | drive, search, click_type | Search Drive for invoice and open the newest one. | Search Drive for “bill” and open the most recent one. |
| `drive_sort` | 1 | drive | Sort the files by size. | Sort by file size. |
| `drive_empty_trash` | 2-3 | drive, dialog | Empty the trash. | Empty the trash. |
| `drive_upload` | timed | drive, timed, live | Wait for the upload to finish, then open the first scan. | Wait until the upload finishes, then open the first scanned document. |
| `drive_undo` | timed | drive, timed, toast | Undo that, I didn't mean to delete it. | Undo that. I didn't mean to delete it. |
| `set_bluetooth` | 2-3 | settings | Turn off Bluetooth. | Turn Bluetooth off. |
| `set_dark` | 2-3 | settings | Switch to dark mode. | Switch to dark mode. |
| `set_wifi_join` | 4-9 | settings, dialog, click_type, hover | Connect to the CoffeeHouse wifi, the password is latte2026. | Connect to the CoffeeHouse Wi-Fi network. The password is latte2026. |
| `set_notif_chat` | 2-3 | settings | Turn off notifications for Chat. | Turn off Chat notifications. |
| `set_volume` | 2-3 | settings, slider | Set the volume to about 30 percent. | Set the volume to around thirty percent. |
| `set_24h` | 2-3 | settings | Use 24-hour time. | Switch to a 24-hour clock. |
| `set_update` | 2-3 | settings, live, wait | Check for software updates and install the update. | Check for software updates, then install the update. |
| `set_location` | 2-3 | settings | Stop the Weather app from using my location. | Don't let the Weather app use my location. |
| `set_search` | 4-9 | settings, search, click_type | Find the Night Shift setting and turn it on. | Find the Night Shift setting and enable it. |
| `set_forget` | 4-9 | settings, menu, dialog | Forget the Airport_Free network. | Forget the Airport_Free network. |
| `set_input` | 4-9 | settings, dialog | Add Japanese as an input source. | Add a Japanese input method. |
| `set_storage` | 2-3 | settings, answer, read | How much free storage do I have? | How much storage space do I have left? |
| `set_dnd` | 4-9 | settings, menu | Turn on Do Not Disturb until tomorrow morning. | Turn on Do Not Disturb until tomorrow morning. |
| `set_lowpower` | 2-3 | settings, menu | Turn on low power mode when I'm on battery. | Set low power mode to turn on when running on battery. |
| `set_timezone` | 2-3 | settings, menu | Change the time zone to Tokyo. | Set the time zone to Tokyo. |
| `x_mail_to_cal` | 4-9 | cross_app, mail, calendar, read, click_type | Add the design review from Lisa's email to my calendar. | Add the design review in Li Na's email to my calendar. |
| `x_wifi_mail` | 10+ | cross_app, chat, mail, read, scroll, click_type, autocomplete | Email Sarah the guest wifi password that Emma posted in chat. | Email Chen Jing the guest Wi-Fi password Wu Ting posted in chat. |
| `x_cal_to_chat` | 4-9 | cross_app, calendar, chat, read, click_type | Tell Lisa in chat what time my dentist appointment is on Friday. | Tell Li Na in chat what time I'm seeing the dentist on Friday. |
| `x_shop_to_sheet` | 4-9 | cross_app, shop, sheet, search, read, click_type | Look up the price of the Nimbus desk lamp and put it in cell B10 of the budget sheet. | Look up the price of the Yunduo desk lamp and enter it in B10 of the budget sheet. |
| `x_save_attachment` | 4-9 | cross_app, mail, drive, hover, dialog | Save the invoice PDF from the Contoso email to the Finance folder in Drive. | Save the bill PDF from the Kangtuo Cloud email to the Finance folder in Drive. |
| `x_dnd_chat` | 4-9 | cross_app, settings, chat, click_type | Turn on Do Not Disturb, then tell Lisa in chat I'm heads down for an hour. | Turn on Do Not Disturb, then tell Li Na in chat I'll be focusing on work for an hour. |
| `x_doc_to_mail` | 4-9 | cross_app, docs, mail, read, click_type | Reply to Ken's email with the launch date from this doc. | Reply to Zhao Lei's email with the launch date in this document. |
| `x_chat_to_cal` | 4-9 | cross_app, chat, calendar, read, click_type | Ken wants the design review on Friday. Put it on my calendar for Friday at 3:30 PM. | Zhao Lei wants the design review on Friday. Create a calendar event for me at 3:30 PM on Friday. |
| `x_sheet_to_chat` | 4-9 | cross_app, sheet, chat, read, click_type | Send Sarah the Q1 total for salaries from this sheet in chat. | Send Chen Jing the first-quarter salary total from this sheet in chat. |
| `x_link_to_chat` | 4-9 | cross_app, drive, chat, clipboard | Copy the link to the pitch deck and send it to Tom in chat. | Copy the link to the fundraising pitch deck and send it to Wang Qiang in chat. |
| `x_priya_call` | timed | cross_app, mail, calendar, timed, live, notification, click_type | Priya is about to email me about a call. When it arrives, put the call on my calendar. | Sun Yue is about to email me to arrange a call. When the email arrives, add the call to my calendar. |
| `x_wifi_from_chat` | 4-9 | cross_app, chat, settings, read, scroll, dialog, click_type | Connect to the Northwind-Guest wifi using the password Emma posted in chat. | Use the password Wu Ting posted in chat to connect to Northwind-Guest Wi-Fi. |
| `x_order_mail` | 10+ | cross_app, shop, mail, click_type, autocomplete | Check out my cart, then email the order number to Omar. | Check out the cart, then email the order number to Zhou Jie. |
| `long_inbox` | 10+ | long, mail, hover, click_type | Archive the Cloudly newsletter. → Now star Lisa's email about the design review. → And reply to Maya: sounds good, see you Thursday. → Last thing, forward the Contoso invoice to Sarah. | Archive the Yunduo Weekly email. → Then star Li Na's email about the design review. → Now reply to Zhang Min: OK, see you Thursday. → Finally, forward the Kangtuo Cloud bill to Chen Jing. |
| `long_shop` | 10+ | long, shop, search, click_type | Search for a desk lamp. → Open the Nimbus one. → Add it to my cart. → Go to checkout and use the code SAVE10. → Express shipping, and place the order. | Search for desk lamps. → Open the Yunduo one. → Add it to the cart. → Go to checkout and use the promo code SAVE10. → Choose express shipping, then place the order. |
| `long_meeting` | 10+ | long, cross_app, mail, calendar, chat, click_type | Open Lisa's email about the design review. → Add that meeting to my calendar. → Then tell Lisa in chat I'll be there. | Open Li Na's email about the design review. → Add that meeting to my calendar. → Then tell Li Na in chat I'll be there. |
| `long_settings` | 10+ | long, settings, slider | Turn on dark mode. → Set the volume to 20 percent. → Turn off Bluetooth. → And turn on Do Not Disturb. → Oh, and switch the clock to 24-hour time. | Turn on dark mode. → Set the volume to twenty percent. → Turn off Bluetooth. → Then turn on Do Not Disturb. → Oh, right, switch the clock to 24-hour time. |
| `long_drive` | 10+ | long, drive, dialog, menu | Create a folder called Invoices. → Move the two invoice PDFs from Finance into it. → Now share that folder with Sarah. | Create a folder called “Invoices”. → Move the two bill PDFs from the Finance folder into it. → Then share that folder with Chen Jing. |
| `long_sheet` | 10+ | long, sheet, menu, answer | Go to the team sheet. → Sort it by name. → Make the header row bold. → Who has the highest salary? → Put the average salary in D12. → And rename the spreadsheet to Team 2027. | Switch to the team sheet. → Sort by name. → Bold the header row. → Who has the highest salary? → Enter the average salary in D12. → Then rename the spreadsheet to 2027 Team. |
| `long_chat` | 10+ | long, chat, hover, click_type | Open the design channel. → Give Ken's question a thumbs up. → Reply in the thread: Friday works for me. → Then tell Tom in a DM to review the mockups. → And mute the random channel. | Open the design channel. → Give Zhao Lei's question a thumbs up. → Reply in the thread: Friday works for me. → Then send Wang Qiang a direct message asking him to look over the mockups. → Now mute the chitchat channel. |
| `long_docs` | 10+ | long, docs, dialog, click_type | Rename the doc to Launch plan v2. → Replace Acme with Contoso everywhere. → Resolve Lisa's comment. → And share it with Tom as an editor. | Rename the document to Launch Plan, Second Edition. → Replace all occurrences of Aikemei with Kangtuo. → Mark Li Na's comment as resolved. → Then share it with Wang Qiang and grant editing permissions. |

## 6. Self-check results

A task-by-task check against `closed_loop.tasks.WORLD` found 148 task types in the table, 148 entries per language, and 296 distinct task IDs. Each language has 296 goal variants and 261 question points; neither counts as extra tasks. Of the 8 long conversations, `long_meeting` also carries the `cross_app` tag. Counting it under long conversations leaves 13 types in the separate cross-app group, versus 14 by tag. S2 still has 90 tasks, excluding `world`.

At `fe94df9`, running `PYTHONPATH=src:tools python -m pytest -q tests/test_world.py -m 'not desktop'` from `server` yielded 14 passes; 3 desktop cases did not run. The checks covered task registration and bilingual data structures, decisions and actions on simulated states, the order in which follow-up requests trigger in long conversations, answer matching, and page script syntax. This result is not a desktop success rate for the 296 tasks.

## 7. Known limitations

- `mail_archive_en`, `mail_review_time_zh`, and `long_settings_en` were not rechecked on a real desktop. They use a scripted policy and test tones, so even a pass would only verify the desktop pipeline, not that the model understood speech. Control positions, obstructions, focus, dragging, and the timing of dynamic events still need testing in a browser.
- The script can read app state and control bounding boxes. The model only sees screenshots, hears audio, and receives command results. The fact that the script can propose an action does not mean the screen contains enough information or prove that every change of goal is achievable from any intermediate state.
- Checkers verify only the state specified by the task definition. Answers are matched against predefined words and phrases, without checking the full response for contradictions. When tasks are chained, success on one does not imply that other data remained unchanged.
