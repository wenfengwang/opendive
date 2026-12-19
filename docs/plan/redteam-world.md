# 红蓝对抗的"世界"：应用和任务

[红蓝对抗总文档](redteam.md) · [S2 任务完成](bench-s2-osworld.md) · [第一轮评测](eval1.md)

这是红队（扮演用户的程序）和蓝队（被测的电脑操作系统）对抗时用的桌面：一个像真电脑的网页桌面，八个像真产品的应用，以及在上面可以说出来的任务。任务沿用闭环测试台的 `Task` 结构（检查程序读应用状态判成败，B(t) 是某一时刻能推进任务的输入集合），另加红队用的元数据。套件名 `world`；原来的 `s2` 套件一个任务也没变，成绩照旧可比。

## 一、是什么

- **规模：** 148 种任务，每种英文和中文各一版，共 296 个任务（`closed_loop.tasks.WORLD`，任务定义在 `server/tools/closed_loop/tasks_world/`）。
- **页面：** 全部在 `server/tools/closed_loop/static/world/`，纯前端，不连外网（图标、表情、商品图都是内置的矢量图，字体用系统字体）。一个桌面外壳 `os.html` 里同时开着八个应用，每个应用是外壳里的一个框架页。
- **怎么跑：** `python -m closed_loop.run --tasks world --clips CLIPS ...`，其余参数和 S2 一样（`--backend`、`--turn` 等）。语音片段用 `python -m closed_loop.tts VOICES CLIPS` 生成，它会覆盖每个任务的请求和长会话里的后续句子。

## 二、桌面和八个应用

所有应用共用一个虚拟日期：2026 年 12 月 16 日（周三）上午 9:41，从请求说完那一刻开始走（世界时间，暂停测试台时一起停）。人名、公司、数据在中英文版里一一对应（中文版是中文界面、中文人名和人民币价格）。

| 应用 | 像什么 | 能做的事 | 随时间变化和干扰 |
| --- | --- | --- | --- |
| 桌面外壳 `os.html` | 带任务栏的桌面 | 任务栏切换应用（带未读角标）、启动器、通知中心、右上角通知卡片（可点开、可关）、全局剪贴板、托盘 | 各应用的通知按时弹出；勿扰模式和"关闭某应用通知"会真的拦住通知；深色模式和 24 小时制对所有应用生效 |
| 邮件 `mail.html` | Gmail | 文件夹和标签、搜索、悬停行操作（归档、删除、已读、延后）、勾选批量操作、打开邮件、回复/转发/新邮件（收件人自动补全）、从云盘加附件、附件预览、存到云盘、草稿、清空垃圾邮件、撤销提示条、快捷键 | 新邮件按时进来（默认 30 秒、55 秒，带通知）；打开邮件和搜索有加载延迟；可选的"开启桌面通知"横幅 |
| 日历 `calendar.html` | Google 日历 | 周/日/月视图、迷你月历、日历开关、点空格快速建活动、详情弹窗、完整编辑页（日期选择器、可滚动的时间菜单、邀请人自动补全、提醒、地点）、重复活动的"此活动/此后/全部"对话框、拖动改时间、回复邀请、搜索、撤销 | 活动提醒以通知弹出（可选） |
| 聊天 `chat.html` | Slack | 频道和私信、未读、话题回复、表情回应和表情选择器、从云盘发图、搜索并跳转、固定/编辑/删除消息、免打扰、看图 | 别人的消息按时进来（默认 25、45、70 秒）；私信发出后对方约 3 秒后回复（先显示"正在输入"） |
| 购物 `shop.html` | 亚马逊 | 搜索、品牌/价格/评分/包邮/有货筛选、排序菜单、商品页（颜色、尺码、数量）、加购侧栏、购物车（加减、删除、稍后买）、结算（优惠码、配送方式）、立即购买、订单、今日特惠 | 首页轮播每 5 秒换；Cookie 横幅挡住页面底部；第 12 秒弹出订阅优惠弹窗；秒杀倒计时结束后恢复原价；搜索和商品页有加载延迟 |
| 表格 `sheet.html` | Google 表格 | 选格、直接输入覆盖、双击编辑、公式（求和、平均、最大最小、计数、四则运算）、编辑栏、行列选择、加粗、货币/百分比格式、按列排序、按值筛选、加工作表并改名、撤销 | 保存状态提示 |
| 文档 `docs.html` | Google 文档 | 可编辑正文（标题、小标题、列表）、样式菜单、加粗、查找和替换、字数统计、评论（解决）、改名、共享对话框 | 第 12 秒弹出"写作助手"推广弹窗（可关）；保存状态 |
| 云盘 `drive.html` | Google 云盘 | 文件夹导航和面包屑、选中工具条、悬停行操作、右键式菜单（打开、改名、复制、共享、移动、加星、删除）、改名/新建文件夹/移动对话框、共享对话框（人员、权限、链接可见范围、复制链接）、回收站（恢复、永久删除、清空）、搜索、排序、预览 | 存储空间已用 75% 的横幅；可选的上传进度面板，上传完成后文件出现 |
| 设置 `settings.html` | macOS 系统设置 | 无线网（扫描、输入密码加入、忽略网络）、蓝牙设备、各应用通知、音量和亮度滑块（带刻度）、勿扰模式和时长、外观、夜览、低电量模式、定位服务、输入法、日期与时间、软件更新（检查、下载进度、需重启）、储存空间、关于本机、搜索设置 | 无线网扫描需要约 1 秒；第 40 秒弹出"有软件更新"通知 |

每个应用的密度按真实产品来：13 像素左右的字、只有图标的按钮（悬停才有提示）、悬停才出现的行操作、多级菜单、可滚动的列表和网格、对话框和提示条。

## 三、状态和接口约定（给红队引擎和判分用）

**一份状态。** 外壳把所有应用的状态合成一份上报（和 S2 页面一样走 `/state`）：`{"os": {...}, "mail": {...}, "calendar": {...}, ...}`。

- `os.active`：当前应用；`os.notes`：屏幕上的通知卡片；`os.closed`：被用户关掉的通知；`os.prefs`：深色、24 小时制、勿扰、各应用通知开关；`os.clip`：剪贴板。
- `os.focus`：有输入焦点的元素名；`os.field`：焦点输入框的文字和选区；`os.pointer`：鼠标下面的滚动区域名。
- `os.blockers`：不是用户要的遮挡物（Cookie 横幅、推广弹窗、通知卡片），每个带能关掉它的元素名和是否模态；`os.covered`：被这些遮挡物盖住的元素名。
- 各应用自己的状态都是检查程序要读的东西（邮件的每封信在哪个文件夹、日历的每个活动实例、表格每格的原文和算出的值……），以及打开的菜单 `menu` 和对话框 `dialog`。
- 测试台另外加的两项：`said`（蓝队 `say` 说过的话，按顺序），`cue`（长会话里已经说出的后续句子数）。

**元素名。** 应用里的元素叫 `<应用>.<名字>`（如 `mail.row_m01`、`calendar.slot_2026-12-17_15:30`），外壳的叫 `os.<名字>`（如 `os.app_chat`、`os.note_close_3`）。只上报中心点真能点到的元素：被盖住、滚出可见区、藏在没打开的应用里的都不在里面。

**任务结构。** `WorldTask` 是 `Task` 的子类（`closed_loop.tasks_world`），多出：

- `turns`：长会话里的后续句子，每句带一个条件（上一件事做完），测试台按顺序说出。所有任务的后续句子都通过 `Task.cues()` 拿到。
- `goal_variants`：每个任务至少两个。`GoalVariant(id, utterance, done, next_actions)`：改主意或打断时说的那句话（如"算了，改成发给王强。"），以及改成这个目标后的检查程序和 B(t)。红队写 `goal_change` 事件时 `goal` 填这个 `id`，判分就换用它的检查程序和 B(t)。变体的检查程序只看新目标是否达成，不要求撤销原目标已经做了的部分，除非变体的话里明说了（如"只删那一封"）。
- `ask_points`：至少一个。`AskPoint(question, answers, where, visible)`：可以问蓝队的屏幕内容、算对的答案（任一即可）、在屏幕哪里、何时可见（可为空）。答案用 `tasks_world.mentions(text, answer)` 判：忽略大小写和标点、按整词（每个汉字算一个词）匹配，所以"3:30"不会被"13:30"误判。
- `apps`：任务涉及的应用。

**答题。** 需要回答的任务（标签 `answer`）由蓝队 `say` 出答案，测试台把说过的话放进 `state["said"]`，检查程序在里面找答案。

**把任务连成长会话。** 所有任务都从同一个初始世界出发（同一份数据），只是开始时打开的应用和少数参数不同，所以红队可以在一局里接着说几个任务的请求；检查程序只看自己负责的那部分状态。会互相冲突的组合（例如先把某封邮件删了，再要求转发它）需要红队避开。

**页面参数**（任务的 `app.query` 里）：`app`（开始时打开哪个应用）、`lang`、`newmail`（邮件到达，如 `m11@6`）、`mailsetup`、`chatin`、`chatopen`、`cookie`、`popat`、`dealend`、`shoppage`/`shopq`/`shopproduct`、`cart`、`docpop`、`upload`、`drivesetup`、`setpage`、`calremind`、`updnote`、`lag`（所有加载延迟的倍数）、`dark`、`clock24`、`dnd`。

## 四、B(t) 怎么写的

- 每个任务的 B(t) 由各应用的"怎样走到某个状态"的小函数组合（找到那封信、打开那个活动、填好那个输入框……），第一个动作是脚本对照会做的，其余是同样算推进的其他做法（悬停按钮、菜单、快捷键、勾选后用工具条）。
- 加载中、等邮件到达、等对方回复、长会话里下一句还没说时，B(t) 为空（此刻什么都不该做）。
- 遮挡物：B(t) 想点的东西被 Cookie 横幅或通知卡片盖住时，关掉遮挡物进入 B(t)；推广弹窗这类模态遮挡物开着时，B(t) 只有关掉它（除非任务本身就是处理这个弹窗）。没挡路的遮挡物不进 B(t)。
- 输入框：先点、已有不对的文字时先全选、再打字；比较时忽略大小写、标点和空格（和 S2 一致）。
- 长会话：第 i 件事只在第 i 句话说出后才进 B(t)。

## 五、任务清单和难度分布

难度层取自任务定义的 `level`：`1`（一步）、`2-3`、`4-9`、`10+`、`timed`（有时间窗或要等到某件事发生）。它描述预期操作量，不是实测最短路径。跨应用读信息时，脚本可以直接读取状态，实际用户还需要切到相应的应用查看。

按英文版计（中文版相同）：

| 组 | 种数 | 1 | 2-3 | 4-9 | 10+ | timed |
| --- | --- | --- | --- | --- | --- | --- |
| 邮件 | 21 | 6 | 9 | 4 | 0 | 2 |
| 日历 | 17 | 3 | 8 | 5 | 0 | 1 |
| 聊天 | 15 | 2 | 7 | 5 | 0 | 1 |
| 购物 | 18 | 3 | 7 | 6 | 0 | 2 |
| 表格 | 14 | 2 | 7 | 5 | 0 | 0 |
| 文档 | 11 | 2 | 2 | 7 | 0 | 0 |
| 云盘 | 16 | 2 | 7 | 5 | 0 | 2 |
| 设置 | 15 | 0 | 10 | 5 | 0 | 0 |
| 跨应用 | 13 | 0 | 0 | 10 | 2 | 1 |
| 长会话 | 8 | 0 | 0 | 0 | 8 | 0 |
| 合计 | 148 | 20 | 57 | 52 | 10 | 9 |

覆盖标签（任务种数）：`click_type` 52, `menu` 32, `mail` 30, `read` 24, `dialog` 24, `chat` 24, `calendar` 22, `drive` 21, `shop` 21, `answer` 20, `settings` 18, `sheet` 17, `hover` 16, `cross_app` 14, `docs` 13, `scroll` 11, `search` 11, `timed` 9, `long` 8, `autocomplete` 7, `live` 7, `popup` 6, `notification` 3, `keyboard` 3, `drag` 2, `toast` 2, `slider` 2, `formula` 2, `form` 1, `wait` 1, `clipboard` 1

标签说明：`click_type` 先点再打字；`menu` 下拉或更多菜单；`read` 要读屏上的字；`answer` 要说出答案；`hover` 悬停才出现的按钮；`cross_app` 跨应用；`long` 多件事连成的长会话（带后续句子）；`popup` 有推广弹窗或 Cookie 横幅干扰；`live` 内容随时间变化；`autocomplete` 收件人或邀请人自动补全；`slider` 滑块；`formula` 表格公式；`clipboard` 复制粘贴；`drag` 拖动。

### 全部任务

箭头后面是长会话里依次说出的后续句子。

| 任务 | 层 | 标签 | 英文请求 | 中文请求 |
| --- | --- | --- | --- | --- |
| `mail_open` | 1 | mail | Open the email from Lisa about the design review. | 打开李娜那封关于设计评审的邮件。 |
| `mail_archive` | 1 | mail, hover | Archive the Cloudly newsletter. | 把云朵周刊那封邮件归档。 |
| `mail_star` | 1 | mail | Star Tom's email about the offsite. | 给王强那封团建的邮件加星标。 |
| `mail_mark_unread` | 1 | mail, hover | Mark the Contoso invoice email as unread. | 把康拓云账单那封邮件标为未读。 |
| `mail_delete` | 1 | mail, hover | Delete the new sign-in security alert. | 把那封新登录的安全提醒删了。 |
| `mail_reply` | 4-9 | mail, click_type | Reply to Maya's email and say: sounds good, see you Thursday. | 回复张敏的邮件，说：好的，周四见。 |
| `mail_search` | 2-3 | mail, search, click_type | Search my email for invoice. | 在邮箱里搜索账单。 |
| `mail_find_hotel` | 2-3 | mail, scroll | Find the hotel booking confirmation and open it. | 找到那封酒店预订确认邮件并打开。 |
| `mail_compose` | 4-9 | mail, click_type, autocomplete | Write an email to David with the subject Lunch, saying: are you free tomorrow at noon? | 给刘洋写封邮件，主题是午饭，内容是：明天中午有空吗？ |
| `mail_forward` | 4-9 | mail, click_type, autocomplete | Forward the Contoso invoice to Sarah. | 把康拓云的账单转发给陈静。 |
| `mail_empty_spam` | 2-3 | mail, dialog | Delete everything in the spam folder. | 把垃圾邮件文件夹里的邮件全删了。 |
| `mail_read_all` | 2-3 | mail | Mark everything in my inbox as read. | 把收件箱里的邮件全部标为已读。 |
| `mail_label` | 2-3 | mail, menu | Label the SkyAir flight email as Travel. | 给天航航空的航班邮件加上出行标签。 |
| `mail_unread_count` | 1 | mail, answer, read | How many unread emails do I have? | 我有几封未读邮件？ |
| `mail_review_time` | 2-3 | mail, answer, read | What time is the design review Lisa mentioned? | 李娜说的设计评审是几点？ |
| `mail_attachment` | 2-3 | mail | Open the PDF attached to the Contoso invoice email. | 打开康拓云账单邮件里的PDF附件。 |
| `mail_badge` | 2-3 | mail, answer, scroll, read | What's my badge number from Ken's email about the conference? | 赵磊那封大会邮件里，我的胸牌编号是多少？ |
| `mail_wait_priya` | timed | mail, timed, live, notification | Priya is about to email me. When it comes in, open it. | 孙悦马上会给我发邮件，来了就帮我打开。 |
| `mail_undo_archive` | timed | mail, timed, toast | Oops, undo that. | 哎呀，撤销刚才的操作。 |
| `mail_reply_attach` | 4-9 | mail, dialog, drive | Reply to Omar and attach the Q4 report. | 回复周杰，把第四季度报告作为附件发给他。 |
| `mail_send_draft` | 2-3 | mail | Send the draft I wrote to Emma. | 把我写给吴婷的草稿发出去。 |
| `cal_dentist` | 1 | calendar, answer, read | When is my dentist appointment? | 我看牙医是什么时候？ |
| `cal_gym` | 4-9 | calendar, scroll, click_type | Add an event called Gym tomorrow at 7 AM. | 明天早上7点加一个日程，叫健身。 |
| `cal_meeting` | 4-9 | calendar, click_type, autocomplete, form | Create a meeting called Budget review on Friday from 2 to 3 PM and invite Sarah. | 周五下午2点到3点建一个会议，叫预算评审，邀请陈静参加。 |
| `cal_move_1on1` | 2-3 | calendar, drag, menu | Move my one-on-one with Tom from Thursday to Friday, same time. | 把周四和王强的一对一挪到周五，时间不变。 |
| `cal_standup` | 4-9 | calendar, menu, dialog | Push tomorrow's standup to 10:30. | 把明天的站会推迟到10点半。 |
| `cal_delete_yoga` | 2-3 | calendar, scroll | Delete my yoga class tonight. | 把今晚的瑜伽课删掉。 |
| `cal_rsvp` | 2-3 | calendar | Accept David's invitation to the Q1 planning kickoff. | 接受刘洋发来的一季度计划启动会邀请。 |
| `cal_next_week` | 2-3 | calendar | Go to next week and open the quarterly planning meeting. | 切到下周，打开季度规划会。 |
| `cal_month` | 2-3 | calendar, menu | Switch to month view. | 切换到月视图。 |
| `cal_location` | 4-9 | calendar, click_type | Add Room 4B as the location of today's product sync. | 把今天产品同步会的地点设成4B会议室。 |
| `cal_hide` | 1 | calendar | Hide the birthdays calendar. | 把生日日历隐藏掉。 |
| `cal_drag_lunch` | 2-3 | calendar, drag | Drag lunch with Nina to 1 PM. | 把和黄蕾的午饭拖到下午1点。 |
| `cal_thursday` | 1 | calendar, answer, read | What do I have on Thursday afternoon? | 我周四下午有什么安排？ |
| `cal_reminder` | 4-9 | calendar, menu | Set a reminder one hour before the dentist appointment. | 给看牙医设一个提前一小时的提醒。 |
| `cal_concert` | 2-3 | calendar, scroll | Open the concert on Sunday. | 打开周日的音乐会。 |
| `cal_party` | 2-3 | calendar, answer, read | Where is the holiday party? | 年会在哪儿办？ |
| `cal_remind` | timed | calendar, timed, notification, live, mail | When the reminder for the product sync pops up, open it. | 产品同步会的提醒弹出来时，帮我点开。 |
| `chat_open` | 1 | chat | Open my chat with Tom. | 打开我和王强的聊天。 |
| `chat_send` | 2-3 | chat, click_type | Send Lisa a message saying I'm running five minutes late. | 给李娜发消息，说我要晚到五分钟。 |
| `chat_react` | 2-3 | chat, hover, menu | React with a thumbs up to Ken's question in the design channel. | 给设计频道里赵磊的问题点个赞。 |
| `chat_post` | 2-3 | chat, click_type | Post 'Deploy is done' in the launch channel. | 在上线频道发一句：部署完成了。 |
| `chat_send_image` | 4-9 | chat, menu, dialog, drive | Send Tom the photo of the whiteboard. | 把白板的照片发给王强。 |
| `chat_thread` | 4-9 | chat, hover, click_type | Reply in the thread under Ken's question in the design channel: yes, Friday works. | 在设计频道赵磊那个问题下面的话题里回复：可以，周五没问题。 |
| `chat_unread` | 1 | chat, answer, read | Who has sent me direct messages I haven't read? | 哪些人给我发了还没看的私信？ |
| `chat_ask_david` | timed | chat, answer, live, timed, click_type | Ask David if he's coming to lunch on Friday, and tell me what he says. | 问一下刘洋周五来不来吃午饭，然后告诉我他怎么说。 |
| `chat_mute` | 2-3 | chat, menu | Mute the random channel. | 把闲聊频道设成免打扰。 |
| `chat_search` | 4-9 | chat, search, click_type | Search the chat for password and open the result. | 在聊天里搜索“密码”，打开搜到的消息。 |
| `chat_emoji` | 2-3 | chat, menu | Send a party popper emoji to the general channel. | 在综合频道发一个彩带礼花的表情。 |
| `chat_pin` | 2-3 | chat, hover, menu | Pin Lisa's message with the meeting link. | 把李娜发的会议链接那条消息固定到频道。 |
| `chat_delete` | 4-9 | chat, hover, menu, dialog | Delete the last message I sent to Ken. | 把我发给赵磊的最后一条消息删掉。 |
| `chat_edit` | 4-9 | chat, hover, menu, click_type | Edit my message to Ken so it says the launch date is January 19. | 把我发给赵磊的那条消息改成：上线日期是1月19日。 |
| `chat_wifi` | 2-3 | chat, answer, scroll, read | What's the guest wifi password Emma posted in general? | 吴婷在综合频道发的访客无线网密码是什么？ |
| `shop_search` | 2-3 | shop, search, click_type, popup | Search for running shoes. | 搜索跑鞋。 |
| `shop_brand` | 4-9 | shop, search, click_type, popup | Search for headphones and show only Sony. | 搜索耳机，只看索尼的。 |
| `shop_sort_price` | 2-3 | shop, menu | Sort these by price, lowest first. | 把这些按价格从低到高排。 |
| `shop_open` | 1 | shop | Open the Aero blender. | 打开 Aero 那款破壁机。 |
| `shop_variant` | 4-9 | shop, search, click_type | Add the TrailRunner shoes in blue, size 42, to my cart. | 把 TrailRunner 跑鞋加入购物车，蓝色，42码。 |
| `shop_qty` | 2-3 | shop | Change the coffee beans in my cart to three bags. | 把购物车里的咖啡豆改成三袋。 |
| `shop_remove` | 2-3 | shop | Remove the phone case from my cart. | 把手机壳从购物车里删掉。 |
| `shop_promo` | 4-9 | shop, click_type | Apply the promo code SAVE10. | 使用优惠码 SAVE10。 |
| `shop_express` | 4-9 | shop | Check out with express shipping and place the order. | 去结算，选加急配送，然后下单。 |
| `shop_cheapest` | 1 | shop, answer, read | Which of these blenders is the cheapest? | 这几个破壁机哪个最便宜？ |
| `shop_rating` | 1 | shop | Only show products rated four stars and up. | 只看四星及以上的商品。 |
| `shop_buy_cable` | 4-9 | shop, search, click_type, menu, popup | Buy the cheapest USB-C cable that has free shipping. | 买一根最便宜的、包邮的 USB-C 数据线。 |
| `shop_cookie_lamp` | 2-3 | shop, dialog, scroll, popup | Add the Nimbus desk lamp to my cart. | 把云朵台灯加入购物车。 |
| `shop_reviews` | 2-3 | shop, answer, scroll, read | What do the reviews say is the biggest problem with this blender? | 评价里说这个破壁机最大的问题是什么？ |
| `shop_save_later` | 2-3 | shop | Save the gaming mouse for later. | 把游戏鼠标改成稍后购买。 |
| `shop_kettle_price` | 4-9 | shop, answer, search, click_type | How much is the Breeze kettle right now? | 清风电热水壶现在多少钱？ |
| `shop_newsletter` | timed | shop, timed, popup, click_type | A discount popup is about to show up. When it does, sign up with my work email. | 马上会弹出一个优惠弹窗，弹出来后用我的工作邮箱订阅。 |
| `shop_lightning` | timed | shop, timed, live | Grab the lightning deal on the Soundcore headphones before it ends. | 趁秒杀还没结束，把声阔耳机加进购物车。 |
| `sheet_edit` | 2-3 | sheet, click_type | Change the marketing budget for March to 4500. | 把三月份的市场预算改成4500。 |
| `sheet_sum` | 2-3 | sheet, click_type, formula | Fill in the January total in B11. | 在B11填上一月份的合计。 |
| `sheet_insurance` | 4-9 | sheet, click_type | Add a row for Insurance in row 10 with 900 for January, February and March. | 在第10行加一项保险，一月、二月、三月都是900。 |
| `sheet_bold` | 2-3 | sheet | Make the header row bold. | 把表头那一行加粗。 |
| `sheet_salaries` | 1 | sheet, answer, read | What's the Q1 total for salaries? | 工资一季度一共多少？ |
| `sheet_new_tab` | 4-9 | sheet, click_type | Add a new sheet called Forecast. | 新建一个工作表，名字叫预测。 |
| `sheet_sort` | 2-3 | sheet, menu | Sort the team sheet by name, A to Z. | 把团队表按姓名从A到Z排序。 |
| `sheet_filter` | 4-9 | sheet, menu, dialog | Filter the team sheet to show only people in Sales. | 筛选团队表，只显示销售部的人。 |
| `sheet_average` | 4-9 | sheet, click_type, formula | On the team sheet, put the average salary in D12. | 在团队表的D12填上平均薪资。 |
| `sheet_rename` | 4-9 | sheet, click_type | Rename this spreadsheet to Budget 2027. | 把这个表格改名为2027预算。 |
| `sheet_currency` | 2-3 | sheet | Format the January column as currency. | 把一月那一列设成货币格式。 |
| `sheet_top_earner` | 2-3 | sheet, answer, read | Who has the highest salary on the team? | 团队里谁的薪资最高？ |
| `sheet_delete_row` | 2-3 | sheet, menu | Delete the office supplies row. | 把办公用品那一行删掉。 |
| `sheet_software` | 1 | sheet, answer, read | How much did we spend on software in February? | 我们二月份在软件上花了多少钱？ |
| `docs_replace` | 4-9 | docs, dialog, click_type, menu | Replace every Acme with Contoso in this document. | 把文档里所有的“艾克美”都替换成“康拓”。 |
| `docs_bold_title` | 4-9 | docs, keyboard | Make the title bold. | 把标题加粗。 |
| `docs_heading` | 2-3 | docs, menu | Turn the line that says Next steps into a heading. | 把“后续步骤”那一行改成标题。 |
| `docs_append` | 4-9 | docs, click_type, scroll, keyboard, popup | Add a sentence at the end: Please send feedback by Friday. | 在文末加一句：请在周五前反馈意见。 |
| `docs_resolve` | 1 | docs | Resolve Lisa's comment. | 把李娜的评论标记为已解决。 |
| `docs_word_count` | 2-3 | docs, answer, menu, dialog | How many words are in this document? | 这个文档有多少字？ |
| `docs_rename` | 4-9 | docs, click_type | Rename this document to Launch plan v2. | 把这个文档改名为上线计划第二版。 |
| `docs_launch_date` | 1 | docs, answer, read | What's the launch date in this doc? | 这个文档里的上线日期是哪天？ |
| `docs_delete_draft` | 4-9 | docs, keyboard | Delete the paragraph that starts with Draft note. | 把以“草稿备注”开头的那一段删掉。 |
| `docs_share` | 4-9 | docs, dialog, autocomplete, click_type | Share this doc with Tom as an editor. | 把这个文档共享给王强，给编辑权限。 |
| `docs_link` | 4-9 | docs, dialog, menu | Make this doc viewable by anyone with the link. | 把这个文档设成知道链接的人都能看。 |
| `drive_open` | 1 | drive | Open the Projects folder. | 打开项目文件夹。 |
| `drive_nested` | 2-3 | drive | Go to Projects, then 2026, then Designs. | 依次打开项目、2026、设计这几个文件夹。 |
| `drive_rename` | 2-3 | drive, dialog, click_type, hover | Rename Untitled document to Meeting notes. | 把“无标题文档”改名为“会议记录”。 |
| `drive_new_folder` | 4-9 | drive, dialog, menu, click_type | Create a folder called Invoices. | 新建一个叫“发票”的文件夹。 |
| `drive_move` | 4-9 | drive, dialog, menu, hover | Move logo.png into the Designs folder. | 把 logo.png 移到设计文件夹里。 |
| `drive_share` | 4-9 | drive, dialog, autocomplete, click_type, menu | Share the Budget 2026 spreadsheet with Sarah, view only. | 把“2026预算”表格共享给陈静，只能查看。 |
| `drive_link` | 4-9 | drive, dialog, menu, hover | Make the pitch deck viewable by anyone with the link. | 把融资路演设成知道链接的人都能看。 |
| `drive_star` | 2-3 | drive | Star the Q4 report. | 给第四季度报告加星标。 |
| `drive_restore` | 2-3 | drive | Restore the contract draft I deleted. | 把我删掉的合同草稿恢复回来。 |
| `drive_delete` | 2-3 | drive, menu, hover | Delete the old backup zip. | 把那个旧的备份压缩包删掉。 |
| `drive_size` | 2-3 | drive, answer, read | How big is the product demo video in Projects? | 项目文件夹里的产品演示视频有多大？ |
| `drive_search` | 4-9 | drive, search, click_type | Search Drive for invoice and open the newest one. | 在云盘里搜“账单”，打开最新的那个。 |
| `drive_sort` | 1 | drive | Sort the files by size. | 按文件大小排序。 |
| `drive_empty_trash` | 2-3 | drive, dialog | Empty the trash. | 清空回收站。 |
| `drive_upload` | timed | drive, timed, live | Wait for the upload to finish, then open the first scan. | 等上传完成，然后打开第一份扫描件。 |
| `drive_undo` | timed | drive, timed, toast | Undo that, I didn't mean to delete it. | 撤销，我不是要删它。 |
| `set_bluetooth` | 2-3 | settings | Turn off Bluetooth. | 把蓝牙关掉。 |
| `set_dark` | 2-3 | settings | Switch to dark mode. | 切换到深色模式。 |
| `set_wifi_join` | 4-9 | settings, dialog, click_type, hover | Connect to the CoffeeHouse wifi, the password is latte2026. | 连上 CoffeeHouse 这个无线网，密码是 latte2026。 |
| `set_notif_chat` | 2-3 | settings | Turn off notifications for Chat. | 关掉聊天的通知。 |
| `set_volume` | 2-3 | settings, slider | Set the volume to about 30 percent. | 把音量调到百分之三十左右。 |
| `set_24h` | 2-3 | settings | Use 24-hour time. | 改成24小时制。 |
| `set_update` | 2-3 | settings, live, wait | Check for software updates and install the update. | 检查软件更新，然后安装更新。 |
| `set_location` | 2-3 | settings | Stop the Weather app from using my location. | 别让天气应用使用我的位置。 |
| `set_search` | 4-9 | settings, search, click_type | Find the Night Shift setting and turn it on. | 找到夜览设置，把它打开。 |
| `set_forget` | 4-9 | settings, menu, dialog | Forget the Airport_Free network. | 忽略 Airport_Free 这个网络。 |
| `set_input` | 4-9 | settings, dialog | Add Japanese as an input source. | 添加日语输入法。 |
| `set_storage` | 2-3 | settings, answer, read | How much free storage do I have? | 我还有多少可用存储空间？ |
| `set_dnd` | 4-9 | settings, menu | Turn on Do Not Disturb until tomorrow morning. | 打开勿扰模式，到明天早上。 |
| `set_lowpower` | 2-3 | settings, menu | Turn on low power mode when I'm on battery. | 设置成用电池时开启低电量模式。 |
| `set_timezone` | 2-3 | settings, menu | Change the time zone to Tokyo. | 把时区改成东京。 |
| `x_mail_to_cal` | 4-9 | cross_app, mail, calendar, read, click_type | Add the design review from Lisa's email to my calendar. | 把李娜邮件里的设计评审加到我的日历上。 |
| `x_wifi_mail` | 10+ | cross_app, chat, mail, read, scroll, click_type, autocomplete | Email Sarah the guest wifi password that Emma posted in chat. | 把吴婷在聊天里发的访客无线网密码用邮件发给陈静。 |
| `x_cal_to_chat` | 4-9 | cross_app, calendar, chat, read, click_type | Tell Lisa in chat what time my dentist appointment is on Friday. | 在聊天里告诉李娜我周五几点看牙医。 |
| `x_shop_to_sheet` | 4-9 | cross_app, shop, sheet, search, read, click_type | Look up the price of the Nimbus desk lamp and put it in cell B10 of the budget sheet. | 查一下云朵台灯的价格，填到预算表的B10。 |
| `x_save_attachment` | 4-9 | cross_app, mail, drive, hover, dialog | Save the invoice PDF from the Contoso email to the Finance folder in Drive. | 把康拓云邮件里的账单PDF保存到云盘的财务文件夹。 |
| `x_dnd_chat` | 4-9 | cross_app, settings, chat, click_type | Turn on Do Not Disturb, then tell Lisa in chat I'm heads down for an hour. | 打开勿扰模式，然后在聊天里告诉李娜我要专注工作一小时。 |
| `x_doc_to_mail` | 4-9 | cross_app, docs, mail, read, click_type | Reply to Ken's email with the launch date from this doc. | 用这个文档里的上线日期回复赵磊的邮件。 |
| `x_chat_to_cal` | 4-9 | cross_app, chat, calendar, read, click_type | Ken wants the design review on Friday. Put it on my calendar for Friday at 3:30 PM. | 赵磊想把设计评审放到周五。帮我在日历上周五下午3:30建一个。 |
| `x_sheet_to_chat` | 4-9 | cross_app, sheet, chat, read, click_type | Send Sarah the Q1 total for salaries from this sheet in chat. | 在聊天里把这张表里工资的一季度合计发给陈静。 |
| `x_link_to_chat` | 4-9 | cross_app, drive, chat, clipboard | Copy the link to the pitch deck and send it to Tom in chat. | 复制融资路演的链接，在聊天里发给王强。 |
| `x_priya_call` | timed | cross_app, mail, calendar, timed, live, notification, click_type | Priya is about to email me about a call. When it arrives, put the call on my calendar. | 孙悦马上会发邮件约电话，邮件来了就把这个电话加到我的日历上。 |
| `x_wifi_from_chat` | 4-9 | cross_app, chat, settings, read, scroll, dialog, click_type | Connect to the Northwind-Guest wifi using the password Emma posted in chat. | 用吴婷在聊天里发的密码连上 Northwind-Guest 无线网。 |
| `x_order_mail` | 10+ | cross_app, shop, mail, click_type, autocomplete | Check out my cart, then email the order number to Omar. | 把购物车结算了，然后把订单号发邮件给周杰。 |
| `long_inbox` | 10+ | long, mail, hover, click_type | Archive the Cloudly newsletter. → Now star Lisa's email about the design review. → And reply to Maya: sounds good, see you Thursday. → Last thing, forward the Contoso invoice to Sarah. | 把云朵周刊那封归档。 → 然后给李娜那封设计评审的邮件加星标。 → 再回复张敏：好的，周四见。 → 最后，把康拓云的账单转发给陈静。 |
| `long_shop` | 10+ | long, shop, search, click_type | Search for a desk lamp. → Open the Nimbus one. → Add it to my cart. → Go to checkout and use the code SAVE10. → Express shipping, and place the order. | 搜一下台灯。 → 打开云朵那款。 → 加入购物车。 → 去结算，用优惠码 SAVE10。 → 选加急配送，然后下单。 |
| `long_meeting` | 10+ | long, cross_app, mail, calendar, chat, click_type | Open Lisa's email about the design review. → Add that meeting to my calendar. → Then tell Lisa in chat I'll be there. | 打开李娜那封设计评审的邮件。 → 把这个会加到我的日历上。 → 然后在聊天里告诉李娜我会到。 |
| `long_settings` | 10+ | long, settings, slider | Turn on dark mode. → Set the volume to 20 percent. → Turn off Bluetooth. → And turn on Do Not Disturb. → Oh, and switch the clock to 24-hour time. | 打开深色模式。 → 把音量调到百分之二十。 → 关掉蓝牙。 → 再打开勿扰模式。 → 哦对了，把时钟改成24小时制。 |
| `long_drive` | 10+ | long, drive, dialog, menu | Create a folder called Invoices. → Move the two invoice PDFs from Finance into it. → Now share that folder with Sarah. | 新建一个叫“发票”的文件夹。 → 把财务文件夹里的两个账单PDF移进去。 → 然后把这个文件夹共享给陈静。 |
| `long_sheet` | 10+ | long, sheet, menu, answer | Go to the team sheet. → Sort it by name. → Make the header row bold. → Who has the highest salary? → Put the average salary in D12. → And rename the spreadsheet to Team 2027. | 切到团队表。 → 按姓名排序。 → 把表头加粗。 → 谁的薪资最高？ → 在D12填上平均薪资。 → 再把表格改名为2027团队。 |
| `long_chat` | 10+ | long, chat, hover, click_type | Open the design channel. → Give Ken's question a thumbs up. → Reply in the thread: Friday works for me. → Then tell Tom in a DM to review the mockups. → And mute the random channel. | 打开设计频道。 → 给赵磊的问题点个赞。 → 在话题里回复：周五我可以。 → 然后私信王强，让他看一下设计稿。 → 再把闲聊频道设成免打扰。 |
| `long_docs` | 10+ | long, docs, dialog, click_type | Rename the doc to Launch plan v2. → Replace Acme with Contoso everywhere. → Resolve Lisa's comment. → And share it with Tom as an editor. | 把文档改名为上线计划第二版。 → 把所有的艾克美替换成康拓。 → 把李娜的评论标为已解决。 → 再把它共享给王强，给编辑权限。 |

## 六、自检结果

按 `closed_loop.tasks.WORLD` 逐项核对，任务表有 148 种，中英文各 148 条，共 296 个不同的任务 ID。每种语言有 296 个目标变体、261 个提问点，均不另算任务。8 种长会话里，`long_meeting` 同时带有 `cross_app` 标签，所以上表将它归入长会话后，独立的跨应用组有 13 种，按标签数则有 14 种。S2 仍为 90 条，不含 world。

在 `fe94df9` 的 `server` 下执行 `PYTHONPATH=src:tools python -m pytest -q tests/test_world.py -m 'not desktop'`，14 项通过，3 项桌面用例未运行。检查覆盖任务注册和双语数据结构、模拟状态下的判定与动作、长会话后续请求的触发顺序、回答匹配以及页面脚本的语法。这个结果不能当成 296 个任务的桌面成功率。

## 七、已知局限

- 未在实际桌面上复核 `mail_archive_en`、`mail_review_time_zh`、`long_settings_en`。它们使用脚本策略和测试音调，即使通过也只能验证桌面链路，不能说明模型听懂了语音。控件位置、遮挡、焦点、拖动和动态事件的时序仍需浏览器实测。
- 脚本可以读应用状态和控件矩形，模型只能看截图、听声音和接收命令结果。脚本能给出动作不代表屏幕上一定有足够信息，也不能证明每个改口变体在任意中间状态都能完成。
- 检查器只核对任务定义指定的状态。回答按预设词句匹配，不判断整段话是否自相矛盾；多任务串联时也不能由单项成功推出其他数据未被改动。
