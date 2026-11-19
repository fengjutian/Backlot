"""《空山剑影》制片计划：资产表 + 10 镜分镜表 + 时轴。

这是整条流水线的**唯一事实来源**。生图、视频、合成三个阶段都从这里取参数，
所以改一个 seed 或换一张参考图，只需要改这一处。

时间轴严格对齐上游剧本：

    S01 0.0-2.5 | S02 2.5-5.0 | S03 5.0-6.5 | S04 6.5-8.5 | S05 8.5-10.0
    S06A 10.0-12.0 | S06B 12.0-13.0 | S07 13.0-15.0 | S08 15.0-17.5 | S09 17.5-20.0

提示词里的 ``{P1}`` / ``{P2}`` 是参考图槽位占位符，运行时按实际挂载顺序
替换成 ``<Picture 1>`` / ``<Picture 2>``（见 :func:`h3.prompts.substitute_pictures`）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Asset:
    """一张「剧组资产底图」。出好之后被分镜当作参考图锁死角色与场景。"""

    id: str
    title: str
    width: int
    height: int
    seed: int
    prompt: str
    refs: tuple[str, ...] = ()
    anamorphic: bool = False
    note: str = ""


@dataclass(frozen=True)
class Shot:
    """一个镜头。分镜图是它的静态底子，视频是它的动态版本。"""

    id: str
    title: str
    start: float
    duration: float
    width: int
    height: int
    seed: int
    video_seed: int
    frames: int
    prompt: str
    video_prompt: str
    refs: tuple[str, ...] = ()
    note: str = ""
    #: 镜头开头的「定格秒数」。0 表示不定格。
    #:
    #: H3 画出来的片名只在**第一帧**是完整的（实测「空山劍影」墨书在前 12 帧
    #: 由浓转淡，第 13 帧起消失）。直接进片，标题只闪 0.5s，根本来不及读。
    #: 定格一小段再走镜头，能把标题的可读时长拉到 1s 上下——
    #: 而且定格帧和第 0 帧**完全相同**，所以定格结束的瞬间画面毫无跳变。
    head_freeze: float = 0.0

    @property
    def end(self) -> float:
        return round(self.start + self.duration, 3)

    @property
    def shot_index(self) -> int:
        """``[Shot N]`` 里的 N，1 起。"""
        return [s.id for s in SHOTS].index(self.id) + 1


@dataclass(frozen=True)
class Timeline:
    """整片的时间轴。"""

    fps: int = 24
    shots: tuple[Shot, ...] = field(default_factory=tuple)

    @property
    def duration(self) -> float:
        return round(sum(s.duration for s in self.shots), 3)


# --------------------------------------------------------------------------
# 分辨率常量
# --------------------------------------------------------------------------
# H3-Image 按 2048x2048 的**画面面积**调优，所有常用尺寸都刻意维持在 ~4.2MP。
# 全部是 32 的倍数（节点的 step=32）。

ASSET_RES = (2048, 2048)      # A1 定妆照
TURNAROUND_RES = (2720, 1536)  # A2/A3/A4 四视图与道具表
WIDE_RES = (3136, 1344)        # A5 与全部分镜：4.215MP，2.35:1
VIDEO_RES = (1216, 512)        # 视频：2.375:1，32 的倍数


# --------------------------------------------------------------------------
# A1 - A5 资产底图
# --------------------------------------------------------------------------

ASSETS: tuple[Asset, ...] = (
    Asset(
        id="A1",
        title="凌霜定妆照",
        width=2048,
        height=2048,
        seed=19710101,
        refs=(),
        note="全片头号锚点。纯文生图，先把这张脸认准再往下走。",
        prompt=(
            "Film publicity still, waist-up portrait of Ling Shuang, a 26-year-old East "
            "Asian woman swordswoman of the late Ming dynasty, an oval face, long slender "
            "willow-leaf eyebrows, sharp upturned phoenix eyes, a cold alert expression, "
            "faint dark vermilion lip rouge, her black hair gathered into a high topknot bun "
            "secured by a single plain dark wooden hairpin, wearing an undyed off-white "
            "coarse linen cross-collar short robe hand-stitched with visible seams and "
            "slightly worn edges, a charcoal-grey cloth sash tied at the waist, narrow cloth "
            "wrist guards, a Ming dynasty straight double-edged jian sword with a round iron "
            "guard and a short dark-red silk tassel resting diagonally across her back, "
            "standing in three-quarter view against a plain dark grey backdrop, soft "
            "north-facing window daylight from the left, shoulders relaxed, a stern neutral "
            "expression, shoulders and hands visible, sharp focus on the face."
        ),
    ),
    Asset(
        id="A2",
        title="凌霜四视图",
        width=TURNAROUND_RES[0],
        height=TURNAROUND_RES[1],
        seed=19710102,
        refs=("A1",),
        note="核验鞋子与剑鞘形制。上游的『双鞘穿帮』正是靠四视图发现形制没定死。",
        prompt=(
            "Costume test photograph for a 1970s King Hu wuxia film: four full-body views of "
            "the exact same woman from {P1}, arranged left to right in a single horizontal "
            "row on a plain neutral grey backdrop, front view, left side view, back view, "
            "and front view wearing a wide conical woven bamboo hat (douli) with a short "
            "sheer black gauze veil hanging from the brim, identical face, identical "
            "hairstyle, identical undyed linen robe, identical charcoal sash and identical "
            "Ming dynasty straight jian sword with dark-red tassel in every one of the four "
            "views, full body visible from the top of the hat down to the soles of the black "
            "cloth boots, thin vertical dividing lines between the four views, flat even "
            "daylight, orthographic-like turnaround presentation, costume continuity sheet."
        ),
    ),
    Asset(
        id="A3",
        title="核心道具表",
        width=TURNAROUND_RES[0],
        height=TURNAROUND_RES[1],
        seed=19710103,
        refs=(),
        note="定死明代直剑、暗红剑穗与斗笠形制。",
        prompt=(
            "Prop photograph, a Ming dynasty straight double-edged jian sword drawn out and "
            "laid parallel to its empty black lacquered wooden scabbard on a plain neutral "
            "grey cloth surface, round iron guard, straight single-piece blade, a short "
            "dark-red silk tassel tied to the pommel, beside them a wide conical woven "
            "bamboo hat (douli) with a short sheer black gauze veil and a single plain dark "
            "wooden hairpin, the three objects alone on the cloth surface with empty grey "
            "around them, flat even overhead daylight, shot directly from above, top-down "
            "catalogue layout, every object fully inside the frame, product photography."
        ),
    ),
    Asset(
        id="A4",
        title="东厂三番子造型",
        width=TURNAROUND_RES[0],
        height=TURNAROUND_RES[1],
        seed=19710104,
        refs=(),
        note="反派群像，武戏参考锚点。",
        prompt=(
            "Costume test photograph, three Eastern Depot (Dongchang) secret agents of the "
            "late Ming dynasty standing shoulder to shoulder in a row on a plain neutral grey "
            "backdrop, lean and sinister faces, each wearing a narrow-sleeved tea-brown hemp "
            "robe belted at the waist, a tall pointed conical brown felt hat with a narrow "
            "brim, white leather boots, a curved Ming dynasty saber in a plain lacquered "
            "scabbard held down at the side, thin braided hair tucked under the hat, full "
            "body visible, flat even daylight, stern neutral expressions, menacing stillness."
        ),
    ),
    Asset(
        id="A5",
        title="雾中竹林空镜",
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=19710105,
        refs=(),
        anamorphic=True,
        note=(
            "竹林光影与石阶的场景锚点，供人物入画合景。"
            "实战坑：H3-Image 在「场景」类提示词上有强烈的**加人**偏好，"
            "哪怕写了 'the stone path empty, only bamboo, moss and rock in view'，"
            "实测仍画出一名行人（seed bump 1 更是画出 9 人列队）。"
            "结论：纯空镜靠提示词不可靠，本片改为接受这张「有人的场景锚点」，"
            "并在 S02 用正向数量约束 'exactly one person in the frame' 兜住人数。"
        ),
        prompt=(
            "Establishing location shot of an empty mountain forest: a dense forest of tall "
            "straight bamboo on a misty mountain slope at dawn, a narrow mossy stone-step path "
            "winding through the lower right of the frame, thick drifting white smoke filling "
            "the valley behind the bamboo, strong diagonal shafts of sunlight cutting through "
            "the mist from the upper left, damp green moss on the stones, still air, the stone "
            "path empty, only bamboo, moss and rock in view, wide anamorphic framing with "
            "generous empty negative space in the upper half."
        ),
    ),
)


# --------------------------------------------------------------------------
# S01 - S09 分镜（10 镜，S06 拆成 A / B）
# --------------------------------------------------------------------------

SHOTS: tuple[Shot, ...] = (
    Shot(
        id="S01",
        title="极远景 · 山脊独行",
        start=0.0,
        duration=2.5,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2001,
        video_seed=3001,
        frames=73,
        refs=(),
        note="极远景不挂参考图，小人轮廓省算力（实测 32.32s）。",
        prompt=(
            "Extreme wide establishing shot, Song dynasty ink landscape composition: layered "
            "misty mountain ridges receding into luminous white haze, two thirds of the frame "
            "left as empty negative space, a gnarled ancient pine branch silhouette in the lower "
            "left corner, on a narrow stone ridge path in the lower right a single tiny lone "
            "figure in an undyed pale linen robe wearing a conical bamboo hat walks steadily "
            "from right to left carrying a sword at the side, the figure reduced to a small "
            "silhouette dwarfed by the mountains, high angle far distance, the distance too "
            "great for any facial detail, a pure small silhouette."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 1] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Static extreme wide shot of layered misty mountain "
            "ridges, two thirds of the frame empty white haze, a tiny lone robed swordswoman in "
            "a conical bamboo hat walking steadily from right to left along a narrow stone "
            "ridge path in the lower right, a gnarled pine branch silhouette in the lower left, "
            "the figure barely moving, slow drifting valley mist, no camera movement.\n\n"
            "overall_soundscape: Empty mountain wind long through pine needles, very faint "
            "footsteps on stone, distant bamboo creaking, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    Shot(
        id="S02",
        title="远景 · 竹林缓步",
        start=2.5,
        duration=2.5,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2002,
        video_seed=3002,
        frames=73,
        refs=("A1", "A5"),
        note=(
            "人物 + 景别，双参考图（实测 89.19–98.49s）。"
            "实战坑：A5 底图本身带一个人（模型有强烈的'加人'偏好，"
            "写 'the stone path empty' 也压不住），这张参考图会把第二个人带进画面。"
            "解法：像 S05 的 'exactly one scabbard' 那样写**正向数量约束**——"
            "'exactly one person in the frame, a lone swordswoman alone on the stone path'。"
            "场景描述里仍然一个否定词都没有。"
        ),
        prompt=(
            "Wide shot, the same woman from {P1} in an undyed pale linen robe and a wide "
            "conical woven bamboo hat with a short sheer black veil, holding a straight jian "
            "sword loosely in her left hand, walking slowly forward down the mossy stone steps "
            "of the bamboo forest from {P2}, positioned on the right third of the frame, tall "
            "straight bamboo trunks receding into the misty background, diagonal shafts of "
            "sunlight crossing the frame, a few dry bamboo leaves drifting down silently "
            "through the light shafts, mid-wide framing, exactly one person in the frame, a "
            "lone swordswoman alone on the stone path, her face mostly in shadow under the "
            "hat brim."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 2] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Slow subtle lateral tracking shot, a woman in a woven "
            "conical bamboo hat with a short black veil and undyed pale linen robe holds a "
            "straight jian sword loosely in her left hand and walks slowly forward down mossy "
            "stone steps through tall bamboo, positioned on the right third of the frame, "
            "diagonal shafts of sunlight and drifting smoke, a few dry bamboo leaves falling "
            "slowly through the light.\n\n"
            "overall_soundscape: Bamboo leaves rustling high in the canopy, soft fabric and "
            "leather footfall on damp stone, an occasional dry bamboo leaf landing on stone.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    Shot(
        id="S03",
        title="极特写 · 凤眼斜睨",
        start=5.0,
        duration=1.5,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2003,
        video_seed=3003,
        frames=56,
        refs=("A1",),
        note="单人特写，只挂 A1 锁主角（实测 46.56–51.41s）。",
        prompt=(
            "Extreme close-up cropped from her brow to her chin, the woven brim of the conical "
            "bamboo hat cutting diagonally across the top of the frame and casting a soft "
            "shadow over her eye sockets, one sharp phoenix eye snapping to the right in a "
            "sudden alert glance while her head stays perfectly still, pale skin, fine film "
            "grain, a single out-of-focus dry bamboo leaf drifting past her cheek, extremely "
            "shallow depth of field, only her face and the hat brim inside the frame, the "
            "body cropped out."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 3] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Frozen tense extreme close-up cropped from brow to "
            "chin, the woven bamboo hat brim cutting diagonally across the top of the frame, "
            "her sharp phoenix eyes snap suddenly to the right while her head stays completely "
            "still, one out-of-focus green bamboo leaf drifting close past her cheek, all "
            "other motion stopped, camera locked off.\n\n"
            "overall_soundscape: Wind and bamboo abruptly cut to silence for half a second, one "
            "sharp single clapper woodblock hit.\n\n"
            "non_diegetic_music: A single dry Peking opera clapper drum strike, then silence."
        ),
    ),
    Shot(
        id="S04",
        title="极低仰拍 · 番子俯冲",
        start=6.5,
        duration=2.0,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2004,
        video_seed=3004,
        frames=56,
        refs=("A4",),
        note="反派专场，只挂 A4 锁番子造型（实测 57.07s）。",
        prompt=(
            "Extreme low angle static shot looking up at a pale grey overcast sky, three Eastern "
            "Depot agents from {P1} in narrow-sleeved tea-brown hemp robes and tall pointed "
            "brown felt hats plunging straight down out of the swaying bamboo canopy, their robe "
            "sleeves billowing in the wind and their curved sabers raised above their heads, "
            "bamboo crowns bending and snapping, torn leaves bursting into the air around them, "
            "silhouetted against the sky, suspended mid-fall, high speed frozen action."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 4] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Extreme low angle static camera looking up at a pale "
            "grey overcast sky, three Ming agents in narrow-sleeved tea-brown hemp robes and "
            "tall pointed brown felt hats plummet down out of the swaying bamboo canopy toward "
            "the lens, robe sleeves billowing, curved sabers raised overhead, bamboo crowns "
            "bending, leaves bursting apart around them, they fill the upper frame as they "
            "descend.\n\n"
            "overall_soundscape: Sharp bamboo branches snapping and whipsawing, a rising rush "
            "of wind, leaves hissing through the air.\n\n"
            "non_diegetic_music: Fast sparse Peking opera percussion, small gong and woodblock, "
            "accelerating."
        ),
    ),
    Shot(
        id="S05",
        title="中景 · 甩笠出剑",
        start=8.5,
        duration=1.5,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2055,
        video_seed=3005,
        frames=56,
        refs=("A1",),
        note=(
            "实战坑：原写法让模型画出两截木剑鞘。解法是拆开左右手动作，"
            "并显式声明 'exactly one scabbard in frame'。"
        ),
        prompt=(
            "Medium shot, the same woman from {P1} in three-quarter view, knees bent, weight "
            "settled low, the conical bamboo hat spinning away behind her shoulder in mid-air "
            "revealing her high topknot and plain wooden hairpin, her left hand gripping the "
            "single wooden scabbard, the only scabbard in the picture, held horizontally at "
            "her waist, her right hand on the wrapped hilt of the Ming jian sword whose steel "
            "blade emerges two inches from that same scabbard, one thin bright line of "
            "exposed steel, her eyes locked hard to the right outside the frame, coiled and "
            "ready, one sword and one scabbard, a single pair of hands."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 5] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Medium shot, the conical bamboo hat spins off her "
            "shoulder and tumbles away behind her in mid-air revealing her high topknot and "
            "plain wooden hairpin, her right hand pulls the gleaming straight jian sword "
            "smoothly two inches out of the wooden scabbard held in her left hand, a thin "
            "bright line of exposed steel catches the light, her eyes lock hard to the right "
            "outside the frame, she settles into a low coiled stance, camera steady.\n\n"
            "overall_soundscape: A clear ringing metallic draw chime, a single scrape of steel "
            "on wood, the hat cutting the air.\n\n"
            "non_diegetic_music: One clean Peking opera percussion accent."
        ),
    ),
    Shot(
        id="S06A",
        title="中景快切 · 交锋双斩",
        start=10.0,
        duration=2.0,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2006,
        video_seed=3006,
        frames=56,
        refs=("A1", "A4"),
        note="群战，双参考图。",
        prompt=(
            "Medium action shot in drifting smoke and diagonal shafts of light, the same woman "
            "from {P1} in undyed linen robe spinning her body and holding her straight jian "
            "sword horizontally to block a curved Ming saber hacking down from above, a cold "
            "steel highlight along the crossed blades, her linen sleeves and charcoal sash "
            "flaring outward from the turn, on the left edge another agent from {P2} in "
            "tea-brown hemp robe lunging forward with his saber thrust, bamboo leaves "
            "scattering through the backlit smoke, clean Peking opera stage blocking, taut "
            "frozen mid-action."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 6] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Fast handheld martial arts action cut, the swordswoman "
            "spins and parries an overhead curved saber blow with her straight jian sword, "
            "sparks and dry leaves fly through backlit smoke, her undyed linen sleeves and "
            "charcoal sash flare out with the turn, another agent lunges in from the left edge, "
            "clean Peking opera stage blocking, camera jolts slightly with the action.\n\n"
            "overall_soundscape: Crisp steel clash ringing twice, harsh bamboo leaves tearing, "
            "cloth whipping.\n\n"
            "non_diegetic_music: Tight Peking opera drum and cymbal pattern."
        ),
    ),
    Shot(
        id="S06B",
        title="近景快切 · 一剑削竹",
        start=12.0,
        duration=1.0,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2068,
        video_seed=3007,
        frames=39,
        refs=("A1",),
        note=(
            "实战坑：原计划的纯空镜写成 'no people'，结果画面里多出两个大汉。"
            "最终改为让凌霜本人出镜横剑削竹（删掉所有否定词）。"
        ),
        prompt=(
            "Tight close-up, the same woman from {P1} sweeping her straight jian sword "
            "diagonally across the frame, the blade having just sliced a thick green bamboo "
            "stalk cleanly in two, the upper half of the bamboo sliding off the cut and hanging "
            "in the air, splinters and torn leaves suspended in the backlit white mist, her "
            "wooden hairpin and linen collar undisturbed and neat, the blade bright and sharp "
            "against the dark green bamboo."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 7] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Tight close-up kinetic cut, the swordswoman sweeps her "
            "steel jian diagonally and slices a thick green bamboo stalk cleanly in two, the "
            "upper bamboo top slides off the cut and hangs in the air, splinters and torn "
            "leaves suspended in backlit white mist, her wooden hairpin and linen collar "
            "undisturbed, blade bright against dark green bamboo, camera locked.\n\n"
            "overall_soundscape: A crisp bamboo snap and splintering crack, the top section "
            "thudding away.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    Shot(
        id="S07",
        title="极低仰拍 · 倒俯飞刺",
        start=13.0,
        duration=2.0,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2008,
        video_seed=3008,
        frames=56,
        refs=("A1",),
        note="全片视觉高潮。",
        prompt=(
            "Dramatic extreme low angle dynamic shot, the same woman from {P1} diving head "
            "first straight down from the bamboo canopy toward the camera, both hands gripping "
            "the straight jian sword and pointing the blade vertically down at the lens, her "
            "undyed pale linen robe billowing upward behind her, her body cutting a vertical "
            "line through a wall of swirling smoke and blinding diagonal sunlight, bamboo leaves "
            "torn loose around her, fierce roaring descent."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 8] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Dramatic low angle dynamic shot, the swordswoman dives "
            "head first straight down from the bamboo canopy with her jian pointed vertically at "
            "the camera, her undyed pale linen robe billowing upward through glowing sunbeams "
            "and swirling leaves, her body cutting a vertical line through the smoke toward the "
            "lens, the camera holding steady while she fills the frame.\n\n"
            "overall_soundscape: Roaring wind rush building to a scream, bamboo leaves tearing "
            "past the lens.\n\n"
            "non_diegetic_music: Peking opera percussion dropping out, leaving only the wind."
        ),
    ),
    Shot(
        id="S08",
        title="广角固定 · 京剧亮相",
        start=15.0,
        duration=2.5,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2009,
        video_seed=3009,
        frames=73,
        refs=("A1", "A4"),
        note=(
            "关键：提示词写 'stays completely frozen'。实测 H3 能把前景女侠稳稳冻住，"
            "只让后景三个番子慢半拍依次倒地。"
        ),
        prompt=(
            "Wide static shot, the same woman from {P1} landed in the center foreground on the "
            "mossy stone steps, knees deeply bent in a low crouch, the straight jian sword held "
            "horizontally across her chest, head slightly raised, eyes cold and fixed straight "
            "ahead, a complete Peking opera liangxiang pose held perfectly frozen, behind her in "
            "the misty bamboo three agents from {P2} in tea-brown hemp robes collapse one after "
            "another with a beat of delay, one kneeling, one falling backwards, their curved "
            "sabers dropping from their hands onto the stone, white mist drifting between "
            "foreground and background."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 9] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Wide static shot, the heroine stays completely frozen in "
            "a low crouching Peking opera liangxiang pose in the center foreground with her jian "
            "held horizontally across her chest, eyes cold and fixed on the camera, while behind "
            "her three Dongchang agents in tea-brown hemp robes collapse one by one in the misty "
            "background, each half a beat late, their curved sabers dropping onto the stone, "
            "only her robe hem and the drifting leaves move.\n\n"
            "overall_soundscape: Dead silence after the clash, one saber falling on stone in the "
            "distance, faint wind slowly returning.\n\n"
            "non_diegetic_music: One heavy Beijing opera cymbal crash, then total silence."
        ),
    ),
    Shot(
        id="S09",
        title="极远景 · 背影入光柱",
        start=17.5,
        duration=2.5,
        width=WIDE_RES[0],
        height=WIDE_RES[1],
        seed=2010,
        video_seed=3010,
        frames=73,
        refs=("A1",),
        note=(
            "左上角竖排墨书「空山劍影」写进提示词让模型一起画。"
            "若字形不理想，见 docs/04 踩坑与排错手册.md §4 的兜底方案。"
            "实测：墨书只在前 12 帧由浓转淡，第 13 帧起消失，"
            "所以开头定格 0.6s（head_freeze），把标题可读时长拉到约 1.15s。"
        ),
        head_freeze=0.6,
        prompt=(
            "Extreme wide static shot, the same woman from {P1} seen from behind, the conical "
            "bamboo hat back on her head, walking slowly away along the bamboo corridor and "
            "shrinking into a tall vertical column of sunlight and vast white mist at the end of "
            "the path, her silhouette small in the frame, large empty misty negative space in "
            "the upper left where four vertical Chinese calligraphy characters 空山劍影 are "
            "brushed in black ink, bamboo forest towering on both sides, still and Zen."
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 10] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Static extreme wide shot, a lone swordswoman wearing a "
            "conical bamboo hat walks slowly away along the bamboo corridor and shrinks into a "
            "tall vertical column of blinding sunlight and drifting white mist, large empty "
            "misty negative space in the upper left, bamboo towering on both sides, camera "
            "locked off, slow contemplative stillness.\n\n"
            "overall_soundscape: Mountain wind returning slowly, faint bamboo canopy rustling, "
            "her steps fading away into the distance.\n\n"
            "non_diegetic_music: A single clear Zen chime resonance with a long decay into the "
            "wind."
        ),
    ),
)


# --------------------------------------------------------------------------
# 查找辅助
# --------------------------------------------------------------------------

ASSET_BY_ID: dict[str, Asset] = {a.id: a for a in ASSETS}
SHOT_BY_ID: dict[str, Shot] = {s.id: s for s in SHOTS}

#: 全片时长
TOTAL_DURATION = round(sum(s.duration for s in SHOTS), 3)

#: 原始素材总长（不裁剪时）：帧数之和 / fps
RAW_FRAMES = sum(s.frames for s in SHOTS)
RAW_DURATION = round(RAW_FRAMES / 24, 3)


def resolve_refs(ids: tuple[str, ...]) -> list[str]:
    """把引用 id 列表解析成实际存在的资产 id 列表，并校验存在性。"""
    out: list[str] = []
    for ref in ids:
        if ref not in ASSET_BY_ID:
            raise KeyError(f"未知参考图 id: {ref!r}（可用: {', '.join(ASSET_BY_ID)}）")
        out.append(ref)
    return out


def all_shot_ids() -> list[str]:
    return [s.id for s in SHOTS]


def all_asset_ids() -> list[str]:
    return [a.id for a in ASSETS]
