"""娘子，我爱你 · 古装酒楼夫妻（30 秒 / 16:9 / 24fps / 原生中文对白）

**这一段要拍什么**
----------------
北宋，一间白日里的市井酒楼。一对成婚不久的夫妻并排坐在同一张旧榆木桌后，
桌上四盘菜、两碗饭。丈夫 A 在画面左，妻子 B 在画面右，全片不换位。
丈夫嘴还嚼着饭，笑眯眯地说「娘子，我爱你」；妻子嫌他肉麻，一句一句把
「夫妻这一行最忌感情」的规矩压过来。丈夫泄了气，又忍不住偷看她、凑近，
说「下辈子我还要和你在一起啊」。妻子夹菜的手停在半空，缓缓转头，
笑意全无——切过肩，一巴掌，怒气炸开。

**为什么是 4 段连续镜头 + 1 段过肩**
----------------------------------
H3 单段原生对白的稳定单位约 4–9 秒；24 秒的固定机位必须拆成四段，
每段只承担一小段台词，靠**上一段末帧**接力，机位、光线、桌面、人物
姿势都从上一帧长出来。切点落在句号/换气处，四段在成片里按统一速率
时间压缩后接成一条完整的 24 秒固定镜头。

第 5 段是真正的换机位：越过 A 的右肩拍 B，推镜到面部特写，B 扇出
全片唯一一个巴掌。

**声音**
------
台词全部走 H3 原生音视频联合生成，口型同源；环境声只有酒楼人声、
碗筷、衣料摩擦。全片**没有配乐**，每段 sound 结尾写死 no music。

**画幅**
------
1024×576 = 16:9 原生画布，首帧图与视频同画幅；交付 1920×1080。
"""

from __future__ import annotations

from ..assets import Asset
from ..project import Character, Project, ProjectShot

FRAME_RES = (1024, 576)

HUSBAND_LOOK = (
    "the husband, a 27-year-old Chinese man with a broad open face, thick straight "
    "black brows, warm dark eyes with an easy smile, a faint stubble shadow along "
    "the jaw, black hair pulled into a neat topknot tied with a faded indigo cloth "
    "band, wearing a washed indigo-blue cotton cross-collar robe with a dark cloth "
    "belt and the sleeves rolled to the forearms"
)
WIFE_LOOK = (
    "the wife, a 25-year-old Chinese woman with a clear oval face, fine straight "
    "brows, sharp dark almond eyes, a small straight nose, a firm mouth, black hair "
    "combed back into a low bun held by a plain carved wooden hairpin, wearing a "
    "muted olive-green cotton cross-collar jacket with a pale cream inner collar "
    "and a dark grey skirt, small silver hoop earrings"
)

CHARACTERS = (
    Character(id="husband", look=HUSBAND_LOOK, anchor="A1"),
    Character(id="wife", look=WIFE_LOOK, anchor="B1"),
)

ROOM = (
    "a busy old Song-dynasty tavern at midday, a worn dark-elm table in the "
    "foreground, four shallow celadon plates holding braised pork, stir-fried "
    "greens, steamed fish and peanuts, two celadon rice bowls, wooden chopsticks, "
    "a timber lattice window behind the table with soft white daylight falling "
    "through, whitewashed plaster walls, blurred other diners and dark wooden "
    "pillars in the deep background, warm dust hanging in the light"
)

TABLE = (
    "the four celadon plates and the two rice bowls stay in exactly the same "
    "places on the table"
)

MASTER_CORE = (
    "Medium two-shot from the chest up, eye level, the camera locked off: "
    "a husband and wife sit side by side on the near side of a worn dark-elm "
    "table, the husband on frame left and the wife on frame right, both turned "
    "slightly toward each other but facing the camera across the table, their "
    "upper bodies and the food on the table all in frame, " + TABLE + ", " + ROOM +
    ", the husband holds a pair of wooden chopsticks in his right hand and rests "
    "his left hand on his own rice bowl, the wife holds chopsticks in her right "
    "hand with her bowl on the table, both bare-faced with natural skin texture, "
    "35mm lens at a gentle stop, soft daylight, restrained naturalistic "
    "performance"
)

OTS_CORE = (
    "Over-the-shoulder close shot from just behind the husband's left shoulder: "
    "the dark, soft, out-of-focus edge of his indigo cotton robe and the back of "
    "his head fill only the rightmost edge of the frame, very close to the lens; "
    "the wife sits beside him on the same side of the worn elm table, her body "
    "turned toward him, her face at centre-left, from the chest up, close enough "
    "that his cheek is just outside the right edge of frame, her right hand with "
    "chopsticks resting near her bowl, the four celadon plates and two rice "
    "bowls in the lower foreground, " + ROOM + ", the lattice window behind "
    "her, 65mm lens, shallow focus on her eyes, the foreground shoulder soft and "
    "dark"
)

ASSETS = (
    Asset(
        id="A1",
        title="丈夫 A · 定妆（靛青布袍）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=12001,
        style="ancient-tavern",
        prompt=(
            "Casting portrait of " + HUSBAND_LOOK + ", waist-up, seated at a worn "
            "dark-elm table in a busy Song-dynasty tavern at midday, his body "
            "angled slightly toward frame right, his face toward the camera with a "
            "warm easy smile, holding wooden chopsticks in his right hand and "
            "resting his left hand on a celadon rice bowl, four simple dishes and a "
            "second bowl on the table, a timber lattice window behind him with soft "
            "white daylight, blurred tavern in the background, 50mm lens, natural "
            "skin texture, fine 35mm grain"
        ),
    ),
    Asset(
        id="B1",
        title="妻子 B · 定妆（橄榄绿布衫）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=12002,
        style="ancient-tavern",
        prompt=(
            "Casting portrait of " + WIFE_LOOK + ", waist-up, seated at a worn "
            "dark-elm table in a busy Song-dynasty tavern at midday, her body "
            "angled slightly toward frame left, her face toward the camera with a "
            "cool neutral expression and level eyes, holding wooden chopsticks in "
            "her right hand, a celadon rice bowl on the table, four simple dishes "
            "and a second bowl on the table, a timber lattice window behind her with "
            "soft white daylight, blurred tavern in the background, 50mm lens, "
            "natural skin texture, fine 35mm grain"
        ),
    ),
)

S01A_PROMPT = (
    "integrated_multimodal_description: [Shot 1] Live-action Chinese Song-dynasty "
    "feature film, 35mm, 16:9. The camera is completely locked off in one fixed "
    "medium two-shot at eye level; no pan, no zoom, no push-in, no camera movement "
    "at all. A husband and wife sit side by side on the near side of a worn "
    "dark-elm table in a busy old tavern at midday: the husband on frame left in a "
    "washed indigo cotton robe with a topknot, the wife on frame right in a muted "
    "olive-green jacket with a low bun, their upper bodies and the four celadon "
    "plates and two rice bowls on the table in frame, the timber lattice window "
    "behind them throwing soft white daylight across the table. The husband is "
    "still chewing rice, turns his head toward the wife and says with his mouth "
    "half full, warm and unguarded: 「娘子，我爱你。」 The wife stops her chopsticks "
    "in mid-air, rolls her eyes at him and answers flatly, annoyed: 「吃饭呢，你别这么恶心行不行。」 "
    "The husband looks wounded, gestures with his chopsticks and protests: "
    "「我跟我自己的娘子说句我爱你，怎么就恶心了。」 The four dishes and two bowls stay in "
    "their places, both remain seated, the light and the dust in the air stay the same.\n\n"
    "overall_soundscape: the low murmur of a crowded tavern at midday, chopsticks "
    "tapping celadon, a wooden bench creaking softly, coarse cotton sleeves "
    "rustling, the husband's warm muffled voice speaking Chinese through a mouthful "
    "of rice, then the wife's flat annoyed voice speaking Chinese. No music, no "
    "score, no narration.\n\n"
    "non_diegetic_music: N/A"
)

S01B_PROMPT = (
    "integrated_multimodal_description: [Shot 1 continued] Live-action Chinese "
    "Song-dynasty feature film, 35mm, 16:9. The camera is bolted to a fixed "
    "tripod at the same eye-level medium two-shot as the first frame: the frame "
    "line, the lens distance and the size of the background stay constant from "
    "the first frame to the last, both upper bodies and the tabletop stay fully "
    "visible, and the two actors move inside this fixed frame. The wife, on frame "
    "right, keeps her eyes on her bowl, her face flat and cold, and says slowly "
    "and coolly: 「我们做夫妻这一行，最忌的事就是感情。」 The husband, on frame left, hears "
    "it; his smile fades, his shoulders slump, he looks down at his bowl and his "
    "chopsticks sag in his hand. He stays silent, both stay seated at the table.\n\n"
    "overall_soundscape: a busy tavern at midday, a low wash of nearby "
    "conversation, chopsticks clicking a celadon plate, the rustle of cotton as "
    "the wife reaches for food, her cool measured voice speaking Chinese, then a "
    "small deflating breath from the husband. No music, no score, no narration.\n\n"
    "non_diegetic_music: N/A"
)

S01C_PROMPT = (
    "integrated_multimodal_description: [Shot 1 continued] Live-action Chinese "
    "Song-dynasty feature film, 35mm, 16:9. The camera is bolted to a fixed "
    "tripod at the same eye-level medium two-shot as the first frame: the frame "
    "line, the lens distance and the size of the background stay constant, both "
    "upper bodies and the tabletop stay fully visible. The husband, frame left, "
    "looks up at her and mutters, hurt: 「你这人真没劲。」 He looks down, then adds in a "
    "low voice, trying to explain: 「本来今天涨工资，想跟你分享一下喜悦呢。」 The wife, frame "
    "right, keeps her eyes on her bowl and taps her chopsticks toward him in the "
    "air: 「快点吃你的饭。」 Both lower their heads to their bowls, the table and the "
    "light unchanged.\n\n"
    "overall_soundscape: the low murmur of the tavern, chopsticks tapping a "
    "celadon bowl, a wooden bench creaking, coarse cotton shifting, the husband's "
    "hurt voice speaking Chinese, then the wife's short impatient voice speaking "
    "Chinese. No music, no score, no narration.\n\n"
    "non_diegetic_music: N/A"
)

S01D_PROMPT = (
    "integrated_multimodal_description: [Shot 1 continued] Live-action Chinese "
    "Song-dynasty feature film, 35mm, 16:9. The camera is bolted to a fixed "
    "tripod at the same eye-level medium two-shot as the first frame: the frame "
    "line, the lens distance and the size of the background stay constant, both "
    "upper bodies and the tabletop stay fully visible. Both eat in silence. The "
    "husband, frame left, takes two quick bites of rice, glances sideways at "
    "her, hides a smile, leans a little closer and says softly: 「娘子。」 The wife, "
    "frame right, keeps her head down over her bowl and answers flatly, the exact "
    "words: 「又干嘛你。」 The husband grins wider, and says slowly, word by word, his "
    "eyes on her, the exact words: 「下辈子我还要和你在一起啊。」 The wife's chopsticks stop "
    "in mid-air; she turns her head slowly toward him and stares at him, her "
    "expression going blank, the smile gone, and she holds the stare through the "
    "last frame. Both remain seated, the dishes stay in their places.\n\n"
    "overall_soundscape: a busy tavern at midday, the small wet sound of rice "
    "being chewed close by, a chopstick tapping a bowl, the creak of a wooden "
    "bench, coarse cotton rustling as the husband leans closer, his soft voice "
    "speaking Chinese, the wife's flat annoyed voice speaking Chinese, then "
    "silence and a held breath. No music, no score, no narration.\n\n"
    "non_diegetic_music: N/A"
)

S02_PROMPT = (
    "integrated_multimodal_description: [Shot 2] Live-action Chinese Song-dynasty "
    "feature film, 35mm, 16:9. Over-the-shoulder close shot from just behind the "
    "husband's left shoulder: the soft, dark, out-of-focus edge of his indigo "
    "cotton robe and the back of his head fill only the rightmost edge of the "
    "frame, very close to the lens; the wife sits beside him on the same side of "
    "the worn elm table, her body turned toward him, her face at centre-left, "
    "from the chest up, close enough that his cheek is just outside the right edge "
    "of frame, the four dishes and two bowls in the lower foreground, the lattice "
    "window and blurred tavern behind her. The camera begins one slow, smooth, "
    "continuous push-in toward her face and ends in a tight close-up; one "
    "unbroken move, no cut. At the first instant the wife's left hand whips "
    "across toward frame right and slaps the husband hard across the face just "
    "outside the frame edge, one sharp crack; his head and the shoulder in the "
    "right foreground jolt. She draws her hand back, stares at him, her anger "
    "rising, then snaps: 「这么歹毒的话，你是怎么说出口的。」 Her eyes widen and she spits out "
    "the rest in one breath: 「下辈子我就是当王八，也不跟你在一个池子里。」 She stays seated, her hand "
    "lowered, and strikes only this once; he keeps his hands down and does not "
    "hit back.\n\n"
    "overall_soundscape: a busy tavern at midday, low conversations and chopsticks "
    "on ceramic, then one sharp open-palm slap on skin, a man's short shocked "
    "breath, the rustle of cotton as she draws her hand back, and the wife's "
    "furious voice speaking Chinese, fast and cutting. No music, no score, no "
    "narration.\n\n"
    "non_diegetic_music: N/A"
)

SHOTS = (
    ProjectShot(
        id="S01A",
        title="固定双人中景 · 娘子，我爱你",
        frames=226,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=12101,
        refs=("A1", "B1"),
        characters=("husband", "wife"),
        core=MASTER_CORE,
        motion=(
            "the camera is completely locked off; the husband chews, turns to her "
            "and speaks, the wife stops her chopsticks and answers, the husband "
            "gestures with his chopsticks"
        ),
        sound=(
            "a busy tavern at midday, low conversation, chopsticks on celadon, "
            "cotton sleeves, the husband's warm voice and the wife's flat annoyed "
            "voice, both speaking Chinese. No music, no score"
        ),
        video_prompt=S01A_PROMPT,
        note="开场即固定双人中景：A 左 B 右，四盘菜两碗饭，格子窗日光。",
    ),
    ProjectShot(
        id="S01B",
        title="固定双人中景 · 夫妻这一行最忌感情",
        frames=141,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=12102,
        refs=("prev",),
        characters=("husband", "wife"),
        core=MASTER_CORE,
        motion="the wife keeps her eyes on her bowl and speaks coolly; the husband deflates",
        sound="tavern murmur, chopsticks, cotton, the wife's cool voice, the husband's deflated voice",
        video_prompt=S01B_PROMPT,
        relay_at=-0.05,
        note="接 S01A 末帧，机位不动，只换表演。",
    ),
    ProjectShot(
        id="S01C",
        title="固定双人中景 · 涨工资",
        frames=158,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=12103,
        refs=("prev",),
        characters=("husband", "wife"),
        core=MASTER_CORE,
        motion="the husband explains, the wife taps her chopsticks at him, both eat",
        sound="tavern murmur, chopsticks, the husband's low voice, the wife's short impatient voice",
        video_prompt=S01C_PROMPT,
        relay_at=-0.05,
        note="接 S01B 末帧；这段只有一句解释和一句催促。",
    ),
    ProjectShot(
        id="S01D",
        title="固定双人中景 · 下辈子我还要和你在一起",
        frames=158,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=12104,
        refs=("prev",),
        characters=("husband", "wife"),
        core=MASTER_CORE,
        motion=(
            "both eat, the husband steals a look, leans in and speaks, the wife "
            "freezes with her chopsticks in the air and turns her head slowly"
        ),
        sound="tavern murmur, chewing, a bench creak, the husband's soft voice, the wife's flat voice, then silence",
        video_prompt=S01D_PROMPT,
        note="24 秒固定镜头的收尾：B 转头死盯，接 S02 的过肩起幅。",
    ),
    ProjectShot(
        id="S02",
        title="过肩推镜 · 一巴掌",
        frames=175,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=12201,
        refs=("B1",),
        characters=("wife",),
        core=OTS_CORE,
        motion=(
            "the wife slaps him once, draws her hand back, stares, and speaks; the "
            "camera pushes in slowly to a tight close-up"
        ),
        sound=(
            "tavern murmur, one sharp slap, a shocked breath, cotton rustle, the "
            "wife's furious voice speaking Chinese. No music, no score"
        ),
        video_prompt=S02_PROMPT,
        note="换机位：A 的右肩占右前景，B 居中朝左；推镜到面部特写，全片唯一一巴掌。",
    ),
)

PROJECT = Project(
    name="tavern_couple",
    title="娘子，我爱你",
    style="ancient-tavern",
    asset_refs=("A1", "B1"),
    assets=ASSETS,
    characters=CHARACTERS,
    shots=SHOTS,
    target_lufs=-19.5,
    note=(
        "5 段素材共 858 帧，全部使用；分两组时间压缩成 720 帧 / 30.000s / 16:9 / 24fps。\n"
        "镜头一 24s：S01A-S01D 固定双人中景，末帧接力，统一时间压缩后接成一条。\n"
        "镜头二 6s：S02 过肩推镜，B 扇 A 一巴掌后爆发。\n"
        "A 始终画面左、B 始终画面右；全片坐着，无人离席；无配乐。"
    ),
)
