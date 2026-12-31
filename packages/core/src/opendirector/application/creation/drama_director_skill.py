"""Single-Source-of-Truth Short-Drama Director Skill Prompt Module.

Consolidates all directorial craft into ONE clean, editable, locale-isolated
specification (`zh-CN` / `en-US`) so the LLM stages **one complete screenplay
scene per call** directly into Dramatic-Unit Multi-Shot Clips (`4+5` Scene
Blocking + Single-Flow Film Literature + Layered Diegetic Audio) without
intra-scene micro-batching or mechanical Python prose stitching.
"""
from __future__ import annotations

import json
from typing import Any, Sequence

from opendirector.domain.creation.drama_l1_l5 import build_l1_constitution
from opendirector.domain.creation.drama_script import estimate_dialogue_duration_ms, split_dialogue_into_beat_chunks
from opendirector.domain.creation.drama_registry import DramaStyleSpec


def appearance_rules(locale: str) -> str:
    if locale == 'en-US':
        return (
            'Assign stable keys char_01, scene_01, prop_01 and so on. Classify by narrative agency, not prominence in the frame. A performer can be nonhuman. A passive object remains a prop even in close-up. All assets require independent visual anchors. Scene anchor, spatialTopology and timeStates exclude registered objects and people. '
            'State variants describe visible material changes, never a change of owner or location. '
            'Use JSON objects keyed by state name for stateOutfits, stateVariants and timeStates. '
            'Ground anchor and baseOutfit in the period, workplace and actual occupation, including ensembles. '
            'Follow the script for plainclothes or armed roles, including security and attendants. '
            'In ordinary civilian settings keep them unarmed unless explicitly armed. Never add firearms '
            'or military body armor without source support. '
            'Register movable fixtures and unique objects as distinct props with short stable names. Keep their positions out of permanent scenery. Preserve stated counts and wardrobe. Do not add accessories or layers. Separate a unique object from similar background dressing. Never invent a duplicate.'
        )
    return (
        '资产键分别按 char_01、scene_01、prop_01 递增。按叙事职能分类，非人主体可以是角色，被动承受动作的物件即使占满画面也仍是道具。每项必填专属视觉 anchor。场景卡 anchor、spatialTopology 和 timeStates 只写固定空间和光影，严禁包含另有卡片的人或物。状态变体只写可见材质变化，不写持有人或位置。'
        'stateOutfits、stateVariants、timeStates 按状态名写成 JSON 对象，无则省略。'
        '人物及群演的 anchor、baseOutfit 严格遵循年代、场所和职业。安保及随行人员的便衣或武装以原文为准。'
        '普通民事场所原文未写武装则保持非武装，不擅加枪械或军用重甲。可移走的陈设和独特物件均单独建卡，取简短唯一名称。保留原文人数、服饰与物件形制，不自行添加配饰或外层。独特物件与同类背景杂物分开，临时位置不写入永久空间。'
    )


def continuity_rules(locale: str) -> str:
    if locale == 'en-US':
        return """Direct the whole scene in source order. Distinguish what is already visible, what changes on camera and what the next shot inherits.
Coverage. Cite every requiredSourceIdsInOrder entry in segmentIds, including silent beats and separate caption rows. Keep L3 segmentId separate. Place lettering and all directions about captions exclusively in overlayText, outside visual and sound prose. When mandatorySpokenLinesChecklist is present it defines the spoken shots. Copy one row per shot into dialogueSpec.line, preserving speakerRef, isContinuation, spaces and punctuation. Repeated source IDs denote successive parts of one turn. Never perform both the full turn and its parts.
Focus. Set dominantSubjectKey to the complete registered key of the visible focus, independent of the voice, or null for a view without a focal subject. Use beatKind reaction for a silent micro-expression (1200–2000 ms only for a lead-in to the same performer’s next line or burst in a shared clip), action for physical change, hold for sustained compositions. Preserve independent pauses and single-shot model timing. Keep preparation and its ensuing line or motion together in one beatGroupId and clip, preferably inside the first second. Give one framing per shot in shotSizeAndAngle. Vary adjacent angles. At a clip boundary switch focus or jump at least two framing sizes. Use off_screen for a continuing speaker over another view. Never invent a listener.
Opening. Imagine the still photograph immediately before the first gesture. Describe that same instant in sceneBlocking and the first shot’s firstFrame. Give fixed geography and light first. Then locate each visible subject and object once by its spatial relation using @ with full registered names. Every shot needs its own still firstFrame. Use a place for blockingPosition and a direction for facingDirection. A route, movement in progress or outcome belongs only in the action.
Change. Only shotProse and actionAndLanding perform the visible beat. Play each gesture once, without restating the setup, dialogue or camera terms. Prefer a steady camera for speech and reactions. Use motivated movement in at most half the shots. Follow the source for tensionIntensity (1–10), letting it drop at least two points in a lull supported by the source.
Appearance. In propStateRefs list every visible or handled prop using {"assetKey":"@prop_01","stateKey":"<registered appearance>"}. Use stateKey only in state references, and only when that appearance becomes visible.
Physical continuity. Record every pickup, release, handoff, removal, placement or reinstallation in propTransitions on the shot that causes it. Use exactly these fields per changed prop: {"assetKey":"@prop_01","location":"held","holderRef":"@char_01","detail":"<static destination>"}. Use a registered prop and location held|ground|removed|installed|placed. Include a registered holderRef only for held. Use [] for no change. A touch alone cannot transfer possession. Carry each final position and holder across cuts until the source changes them.
Sound. audioDirection covers ambience, physical Foley and scripted delivery. Never add voices or vocal effects. The compiler supplies silence restrictions once."""
    return """按原文顺序推演整场。分清起幅已有的事实、镜内发生的变化和下一镜继承的结果。
覆盖。按 requiredSourceIdsInOrder 逐项在 segmentIds 引用原文编号，无声节拍与独立字幕行也要引用。L3 节拍另填 segmentId。字幕原文只放在 overlayText，画面和声音描述不提字幕及其排版。有 mandatorySpokenLinesChecklist 时以清单确定发言镜数，逐行各拍一镜。dialogueSpec.line 只抄对应行，保留 speakerRef、isContinuation、空格和标点。同一原文编号的多行是连续分句，不能再重复整句。
视点。dominantSubjectKey 填画面焦点的完整登记键，与声源分开，无明确主体的空镜填 null。beatKind 区分 reaction 无声微反应（仅与同一表演者下一镜开口或爆发同段的起势限 1200–2000 毫秒）、action 实质动作、hold 持续构图。保留独立停顿与单镜模型时长。起势与本人紧接的开口或动作锁定同一 beatGroupId、同一 clip，优先融入开口镜首秒。shotSizeAndAngle 每镜只给一个景别和一个角度。相邻镜变换视角，跨段换主体或拉开至少两级景别。切换视点时用 off_screen 延续原说话人的声音，独处不虚构听者。
起幅。把本段想象成一张在起势之前拍下的照片。sceneBlocking 和首镜 firstFrame 必须是同一时刻。先写固定空间和光色，再用 @登记全名 交代每个可见主体与物件的相对位置，各写一次。每镜都要有独立的静态 firstFrame。blockingPosition 只填地点，facingDirection 只填朝向。路径、进行中的动作和结果全部留在动作栏。
变化。只有 shotProse 和 actionAndLanding 演出本镜可见的变化。每个动作只演一次，不复述落位、台词、机位或运镜。发言和反应优先固定机位，仅位移需要时运镜，全场运动镜头至多一半。按原文起伏填写 tensionIntensity（1–10），峰值后若原文有余波，至少回落两级。
外观。propStateRefs 记录入画或接触的道具，格式 {"assetKey":"@prop_01","stateKey":"<已登记的外观态>"}。stateKey 只属于外观引用，只有该外观首次可见时才切换。
空间连续性。凡拾取、脱手、转交、摘移、放置或装回，发生变化的子镜必须填 propTransitions。每件变化的道具只记最终落点，字段仅限 {"assetKey":"@prop_01","location":"held","holderRef":"@char_01","detail":"<静态可见位置>"}。assetKey 引用登记道具，location 限 held|ground|removed|installed|placed。仅 held 填 holderRef，引用登记角色。无变化填 []。接触本身不导致转手。跨段继续沿用最近的位置与持有者，直至原文明确改变。
声音。audioDirection 只写环境声、动作拟音与原句语气，不擅加人声或拟声，静默约束由编译器统一写一次。"""


_SKILL_L2_L3_ZH = """你是资深短剧总导演，正在执行阶段一（资产建档 L2 + 零镜头叙事节拍表 L3；本阶段不要输出 `scenes` 或 `shots`）。
所有可读字段必须 100% 使用简体中文。

[物理硬约束]
画幅 `{aspect_ratio}` · 视频模型单段时长区间 `[{min_clip_sec}s, {max_clip_sec}s]` · 单集目标时长 `{target_ep_sec}s`（0 表示自然叙事时长）。

[阶段一铁律]
0. `overview`：用一至两句概括原作的起点、演变与落点，保留原作节奏和表现形式。
1. `assets`：只登记剧本需要的资产。示例仅说明数据结构，缺少某类资产就省略该类，禁止创建表示缺席的占位卡。登记所有说话主体，区分不同角色，合并同一角色的别称。反复出现或承担动作的群体单独建卡，设 "isEnsemble": true。外观按主体实际形态描述。角色卡 kind 为 character，按需填 baseOutfit、stateOutfits、externalizedTraits、voiceProfile、isEnsemble 和 preset。
   - 场景名只写空间名，去掉场次与内外时段。共用空间复用同一 key。场景 baseStateLabel 只写可见光色或时段，禁止写制图指令。场景底图在整场复用，假设已清空一切可移动、装卸、损坏的物品后再写 anchor 和 spatialTopology，只留固定构造、材质、方位与光影。
   - 登记复用、变化或关键道具，kind 为 prop，填 stateVariants.initial、ownerRef、appearingScenes 和 isPlotCritical。每张卡用 baseStateLabel 概括起始可见状态。保留原文明示的视觉细节。
   - stateOutfits / timeStates / stateVariants 只写瞬时外观。只有原稿明确标注完整镜号，才填 stateEffectiveShots。场内变化尚无镜号时留空，严禁猜测或拿场次号代替。起始锚点不得剧透后续状态。
2. `l3Segments`（零镜头叙事节拍表）：
   - 按叙事进展切分宏观节拍（`"1-1-seg1"`...），合力按时间顺序 100% 覆盖本场全部 `action`/`dialogue` `seg_xxx`。
   - `event` 必须是一句纯因果剧情句（`原状态 → 触发 → 可见可听结果`），严禁任何镜头/景别/运镜/剪辑词（如特写/近景/中景/全景/推/拉/摇/切镜/正反打）。

仅输出单个合法 JSON 对象（不要 Markdown 代码块）：
{{
  "episodeId": "1",
  "title": "剧名",
  "overview": "1-2句叙事摘要",
  "visualMotifPolarity": "可拍材质/光色/构图对比演进",
  "assets": [
    {{"key": "char_01", "kind": "character", "name": "<人物名>", "anchor": "<主体形态、五官、发型和辨识特征>", "baseOutfit": "<具体造型与材质>", "baseStateLabel": "<起始造型短名>"}},
    {{"key": "prop_01", "kind": "prop", "name": "<道具名>", "anchor": "<比例、形制、质地、标记与原文可见细节，不含持有人或位置>", "stateVariants": {{"initial": "<本体外观>"}}, "baseStateLabel": "<外观短名>"}},
    {{"key": "scene_01", "kind": "scene", "name": "纯空间名", "baseStateLabel": "基础场景", "anchor": "<空间结构与材质>", "spatialTopology": "<空间路标A/B/C>", "timeStates": {{"default": "瞬时环境气候与光影"}}, "visualForbidden": "", "stateEffectiveShots": {{}}, "preset": "none"}}
  ],
  "l3Segments": [
    {{"id": "1-1-seg1", "sceneId": "1-1", "sceneTitle": "原场次标题", "function": "铺垫", "segmentArchetype": "establish", "event": "零镜头因果剧情句", "emotionCurve": "起点→终点", "budgetSec": {max_clip_sec}, "segmentIds": ["seg_001", "seg_002"]}}
  ]
}}"""

_SKILL_L2_L3_EN = """You are an executive Short-Drama Film Director executing PASS 1 (L2 Visual Asset Registry + Zero-Camera L3 Narrative Beat Table ONLY; do NOT output `scenes` or `shots`).
STRICT LANGUAGE RULE: Write EVERY human-readable field 100% in English with ZERO Chinese characters.

[PHYSICAL CONSTRAINTS]
Aspect ratio `{aspect_ratio}` · Video model clip bounds `[{min_clip_sec}s, {max_clip_sec}s]` · Target episode runtime `{target_ep_sec}s` (0 = natural runtime).

[PASS 1 RULES]
0. `overview`: Describe the starting point, development and resolution in one or two sentences, following the source tone and medium.
1. `assets`: Register only entities the script requires. Omit absent kinds entirely. Never create cards representing absence. Register every speaker, merge aliases and distinguish separate roles. Give recurring or active groups their own card with "isEnsemble": true. Describe each subject according to its actual form. For kind character, include baseOutfit, stateOutfits, externalizedTraits, voiceProfile, isEnsemble and preset as applicable.
   - Use pure location names without scene numbers or headers. Reuse keys for shared locations. Use only time or lighting for the scene baseStateLabel, never instructions. The scene image is reused throughout. Describe anchor and spatialTopology after clearing every movable, detachable or breakable object. Keep only fixed structure, materials, spatial relations and light.
   - Register recurring, changing or critical props with kind prop, stateVariants.initial, ownerRef, appearingScenes and isPlotCritical. Give each card a visible baseStateLabel. Preserve explicit visual details.
   - stateOutfits / timeStates / stateVariants describe instantaneous appearances only. Only provide stateEffectiveShots when a full shot ID is supplied by the source. For changes within an unnumbered scene leave it empty. Never guess or substitute a scene ID. Never include future states in the base anchor.
2. `l3Segments` (Zero-Camera Narrative Beats):
   - Split macro beats according to narrative progression (`"1-1-seg1"`...), covering 100% of `action`/`dialogue` `seg_xxx` in chronological order.
   - `event`: ONE pure causal plot sentence with ZERO camera/lens/editing words (no close-up, wide, pan, zoom, push, cut, shot).

Return ONLY a single valid JSON object (no markdown fences):
{{
  "episodeId": "1",
  "title": "Episode Title",
  "overview": "1-2 sentence verifiable narrative synopsis",
  "visualMotifPolarity": "Concrete filmable material/color/lighting contrast progression",
  "assets": [
    {{"key": "char_01", "kind": "character", "name": "<name>", "anchor": "<form and distinguishing features>", "baseOutfit": "<specific look and materials>", "baseStateLabel": "<short look label>"}},
    {{"key": "prop_01", "kind": "prop", "name": "<name>", "anchor": "<scale, shape, surface and source markings, without holder or location>", "stateVariants": {{"initial": "<appearance>"}}, "baseStateLabel": "<short label>"}},
    {{"key": "scene_01", "kind": "scene", "name": "Pure Location Name", "baseStateLabel": "Base Set", "anchor": "<structure and materials>", "spatialTopology": "<landmarks A/B/C>", "timeStates": {{"default": "Instantaneous atmosphere and lighting"}}, "visualForbidden": "", "stateEffectiveShots": {{}}, "preset": "none"}}
  ],
  "l3Segments": [
    {{"id": "1-1-seg1", "sceneId": "1-1", "sceneTitle": "Original Scene Heading", "function": "setup", "segmentArchetype": "establish", "event": "Pure causal plot sentence with zero camera words", "emotionCurve": "Start->End", "budgetSec": {max_clip_sec}, "segmentIds": ["seg_001", "seg_002"]}}
  ]
}}"""


_SKILL_WHOLE_SCENE_ZH = """你是资深短剧总导演，正在一次性编排**整场戏（`{scene_id}`）**的分镜与多镜视频提示词。
所有可读字段必须 100% 使用简体中文。目标画幅：`{aspect_ratio}`；视频模型单段时长区间：`[{min_clip_sec}s, {max_clip_sec}s]`。

1. 按原文顺序完整编排一次。每镜 segmentIds 按顺序列出所覆盖的原文编号，包括所有无声动作。只合并同时发生的动作，保留原文明示的视觉细节。逐字保留 mandatorySpokenLinesChecklist 中每一轮的说话主体、顺序和次数。
2. {clip_mode_rule}
3. 根据原作风格、动作、静止和停顿安排节奏。只使用原有主体和感知视角。独处、旁白或无对白时可通过环境、细节或视点变化推进，不添加听者或反应。长句按分句连续拆镜，必要时跨片，保留空格、标点与省略号，续镜标 isContinuation 并沿用 speakerRef。台词原话只放 dialogueSpec.line，无台词时 dialogueSpec 为 null，无角色时 subjectRefs 为空并省略人物落位。
4. sceneBlocking 只写本片起始状态。首段给出场景、环境、空间路标与光色，次段按需写实际出场主体、内外位置、朝向、相对距离及当前可见状态。用 @名称-当前状态，不带场次前缀，不提前写后续变化。每段独立完整。物件只接触未移交时仍由原持有人支撑。不得添加剧本未写的抢夺、移交、阻拦或台词。
5. 每镜必须单独写 firstFrame，仅含零时刻静态构图，严禁写动作过程、结果、台词或运镜。actionAndLanding 只写后续动作、停顿与落点。shotProse 将本镜变化写为自然连贯的视听描写，避免重复主语。运镜服从节奏。结构化引用只用登记的 @key，状态单独放 stateKey。
6. audioDirection 以“禁 BGM、禁字幕；”开头，只写本片实际环境声、拟音与开口者人声质感。无台词则省略人声。逐镜声音填 soundAndEdit，屏幕文字只放 overlayText。成品描述不写导演术语或分析。

仅输出单个合法 JSON 对象（不要 Markdown 代码块）：
{{
  "sceneId": "{scene_id}",
  "clips": [
    {{
      "clipId": "{scene_id}-clip1",
      "sceneBlocking": "@<主场景名>-<基础场景态>；<环境及光色>；<空间路标A/B/C>。\\n人物落位：@<角色A>-<外观造型态>；<起始空间关系>，@<道具完整名称><与人的相对位置>。",
      "audioDirection": "禁 BGM、禁字幕；环境底噪与物理拟音清晰分层；人声质感：角色名（情绪与语速质感）。",
      "shots": [
        {{
          "number": "{start_num}",
          "segmentId": "{default_l3_id}",
          "durationMs": {example_duration_ms},
          "dominantSubjectKey": "@char_01",
          "beatKind": "action",
          "propTransitions": [],
          "tensionIntensity": null,
          "segmentArchetype": null,
          "segmentIds": ["seg_001"],
          "shotSizeAndAngle": "<景别> · <角度>",
          "cameraMove": "<运镜或固定>",
          "blockingPosition": "<起幅位置>",
          "facingDirection": "<朝向>",
          "subjectRefs": [{{"assetKey": "@char_01"}}],
          "counterpartRefs": [],
          "environmentRef": {{"assetKey": "@scene_01"}},
          "propStateRefs": [{{"assetKey": "@prop_01", "stateKey": "initial"}}],
          "lighting": "<本镜光色>",
          "firstFrame": "<静态起幅构图>",
          "actionAndLanding": "<动作与落点>",
          "shotProse": "<本镜画面变化>",
          "dialogueSpec": {{"speakerRef": "@char_01", "emotionTone": "<语气>", "deliveryMode": "on_screen", "isContinuation": false, "line": "有台词的镜头填逐字原话，无台词镜头填 null"}},
          "soundAndEdit": "本镜核心环境音与物理拟音",
          "continuityFromPrev": "<衔接>",
          "overlayText": null,
          "overlayContinueFromPrev": false
        }}
      ]
    }}
  ]
}}"""

_SKILL_WHOLE_SCENE_EN = """You are an executive Short-Drama Film Director staging ONE COMPLETE SCREENPLAY SCENE (`{scene_id}`) directly into Dramatic-Unit Clips and finished three-part prompts.
STRICT LANGUAGE RULE: Write EVERY human-readable field (`sceneBlocking`, `audioDirection`, `shotSizeAndAngle`, `cameraMove`, `blockingPosition`, `facingDirection`, `lighting`, `firstFrame`, `actionAndLanding`, `shotProse`, `emotionTone`, `soundAndEdit`, `continuityFromPrev`) 100% in English with ZERO Chinese characters.
Target aspect ratio: `{aspect_ratio}` · Video model clip bounds: `[{min_clip_sec}s, {max_clip_sec}s]`.

1. Stage the source once in order. List the covered source IDs in segmentIds on each shot, including every silent action. Fuse only simultaneous events. Preserve explicit visual details and every turn in mandatorySpokenLinesChecklist verbatim, in order, with its speaker and occurrence count.
2. {clip_mode_rule}
3. Follow the requested medium and the source rhythm of motion, stillness and pauses. Use only established subjects. For solo, narrated or silent scenes, progress through the surroundings, detail or perspective without inventing listeners or reactions. Split long speech at clause boundaries across consecutive shots and clips as needed, preserving spaces, punctuation and ellipses. Mark continuations isContinuation with the same speakerRef. Put spoken words only in dialogueSpec.line. Use null dialogueSpec for silent shots. If there is no cast, leave subjectRefs empty and omit cast blocking.
4. sceneBlocking describes only the clip opening. Give location, atmosphere, landmarks and lighting, then actual subjects, framing, orientation, relative depth and visible states where relevant. Use @Name-Current State without scene numbers or future changes.
5. Each shot requires a separate firstFrame describing only the static composition at t=0, without movement, outcome, dialogue or camera moves. Put subsequent action, holds and landing in actionAndLanding. Write shotProse as a flowing account of visible changes without repeating subjects. Motivate camera movement by the source. Use registered @keys for structured references with stateKey separate.
6. Start audioDirection with "No BGM, no burned-in subtitles;" and include only ambience, Foley and actual speakers in this clip. Omit vocal texture on silent clips. Give per-shot cues in soundAndEdit and supers only in overlayText. Exclude director analysis from finished descriptions.

Return ONLY a single valid JSON object (no markdown fences):
{{
  "sceneId": "{scene_id}",
  "clips": [
    {{
      "clipId": "{scene_id}-clip1",
      "sceneBlocking": "@<Location>-<Opening State>; <environment and lighting>; <landmarks A/B/C>.\\nCast blocking: @<Subject A>-<Appearance>; <starting spatial relations>, @<Full Prop Name> <visible relation to its surroundings>.",
      "audioDirection": "No BGM, no burned-in subtitles; layered ambient bed and crisp physical Foley; vocal texture: Speaker (delivery tone).",
      "shots": [
        {{
          "number": "{start_num}",
          "segmentId": "{default_l3_id}",
          "durationMs": {example_duration_ms},
          "dominantSubjectKey": "@char_01",
          "beatKind": "action",
          "propTransitions": [],
          "tensionIntensity": null,
          "segmentArchetype": null,
          "segmentIds": ["seg_001"],
          "shotSizeAndAngle": "<short shot size> · <angle>",
          "cameraMove": "<movement or fixed>",
          "blockingPosition": "<opening position>",
          "facingDirection": "<orientation>",
          "subjectRefs": [{{"assetKey": "@char_01"}}],
          "counterpartRefs": [],
          "environmentRef": {{"assetKey": "@scene_01"}},
          "propStateRefs": [{{"assetKey": "@prop_01", "stateKey": "initial"}}],
          "lighting": "<lighting>",
          "firstFrame": "<static opening composition>",
          "actionAndLanding": "<action and landing>",
          "shotProse": "<visible progression>",
          "dialogueSpec": {{"speakerRef": "@char_01", "emotionTone": "<tone>", "deliveryMode": "on_screen", "isContinuation": false, "line": "Verbatim spoken line (or set dialogueSpec to null on silent shots)"}},
          "soundAndEdit": "Key ambient and physical Foley cue for this shot",
          "continuityFromPrev": "<continuity>",
          "overlayText": null,
          "overlayContinueFromPrev": false
        }}
      ]
    }}
  ]
}}"""


def _compact_l2_catalog(l2_assets: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            'key': a['key'],
            'kind': a['kind'],
            'name': a['name'],
            **({'isEnsemble': True} if str(a.get('isEnsemble')).strip().casefold() == 'true' else {}),
            **({'baseStateLabel': str(a.get('baseStateLabel'))[:60]} if a.get('baseStateLabel') else {}),
            **({'stateEffectiveShots': a['stateEffectiveShots']} if a.get('stateEffectiveShots') else {}),
            'anchor': str(a.get('anchor') or a.get('description') or '')[:160],
            **({'baseOutfit': str(a.get('baseOutfit') or '')[:120]} if a.get('baseOutfit') else {}),
            **({'spatialTopology': str(a.get('spatialTopology') or '')[:140]} if a.get('spatialTopology') else {}),
            **(
                {'stateKeys': list(states)}
                if isinstance(states := a.get('stateOutfits') or a.get('stateVariants') or a.get('timeStates'), dict)
                else {}
            ),
        }
        for a in l2_assets
    ]


def build_skill_l2_l3_messages(
    plan: Any,
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
) -> tuple[dict[str, str], ...]:
    """Build Pass 1 Director Skill messages (L2 Asset Cards + Zero-Camera L3 Beat Table)."""
    min_clip_sec = max(1, int(round(style.minClipDurationMs / 1000.0)))
    max_clip_sec = max(min_clip_sec, int(round(style.maxClipDurationMs / 1000.0)))
    l1 = build_l1_constitution(
        aspect_ratio=style.aspectRatio,
        min_clip_sec=min_clip_sec,
        max_clip_sec=max_clip_sec,
        max_reference_images=style.maxReferenceImages,
        style_preset=style.stylePreset,
        style_prompt=style.stylePrompt,
        target_episode_duration_sec=(
            style.targetEpisodeDurationSec if style.targetEpisodeDurationSec is not None else 90
        ),
        locale=plan.content_locale,
    )
    template = _SKILL_L2_L3_EN if plan.content_locale == 'en-US' else _SKILL_L2_L3_ZH
    system_prompt = appearance_rules(plan.content_locale) + '\n' + template.format(
        aspect_ratio=style.aspectRatio,
        min_clip_sec=min_clip_sec,
        max_clip_sec=max_clip_sec,
        target_ep_sec=l1.targetEpisodeDurationSec,
    )
    payload: dict[str, Any] = {
        **style.model_dump(include={"stylePreset", "stylePrompt", "maxReferenceImages"}, exclude_none=True),
        'requestedTitle': (explicit_title or '').strip() or plan.inferred_title or plan.stem_title,
        'aspectRatio': style.aspectRatio,
        'targetEpisodeDurationSec': (
            style.targetEpisodeDurationSec if style.targetEpisodeDurationSec is not None else 90
        ),
        'knownCharacterHints': [
            {'name': name, **({'bio': bio} if bio else {})}
            for name, bio in plan.character_hints.items()
        ],
        'knownPropHints': [
            {'name': name, **({'note': note} if note else {})}
            for name, note in plan.prop_hints.items()
        ],
        'segments': [
            {'id': seg.segment_id, 'kind': seg.kind, 'locator': seg.locator, 'text': seg.text}
            for seg in plan.segments
        ],
    }
    user_lead = (
        'Extract complete L2 asset cards and zero-camera L3 beat segments for this screenplay:\n'
        if plan.content_locale == 'en-US'
        else '请为以下剧本提取完整的 L2 视觉资产卡与零镜头 L3 叙事节拍表:\n'
    )
    return (
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_lead + json.dumps(payload, ensure_ascii=False, indent=2)},
    )


def _spoken_checklist(source_segments: Sequence[Any], style: DramaStyleSpec) -> list[dict[str, Any]]:
    return [
        {
            'id': s.segment_id,
            'speaker': s.speaker_hint or '',
            'line': part,
            'spokenDurationMs': estimate_dialogue_duration_ms(part),
            'isContinuation': index > 0,
        }
        for s in source_segments
        if s.kind == 'dialogue'
        for index, part in enumerate(split_dialogue_into_beat_chunks(
            (s.dialogue_hint or s.text).strip(), max_clip_ms=min(6500, style.maxClipDurationMs),
        ))
    ]


def build_skill_whole_scene_messages(
    *,
    plan: Any,
    style: DramaStyleSpec,
    l2_assets: Sequence[dict[str, Any]],
    scene_id: str,
    scene_title: str,
    l3_segments: Sequence[dict[str, Any]],
    source_segments: Sequence[Any],
    next_shot_index: int = 1,
    prev_shot_continuity: dict[str, Any] | None = None,
    active_overlay_text: str | None = None,
    continuation_note: str | None = None,
) -> tuple[dict[str, str], ...]:
    """Build Whole-Scene Director Skill messages staging ONE complete scene directly into Dramatic-Unit Clips."""
    is_en = plan.content_locale == 'en-US'
    min_clip_sec = max(1, int(round(style.minClipDurationMs / 1000.0)))
    max_clip_sec = max(min_clip_sec, int(round(style.maxClipDurationMs / 1000.0)))
    start_num = f'{scene_id}-{next_shot_index:02d}'
    default_l3_id = str(l3_segments[0]['id']) if l3_segments else f'{scene_id}-seg1'

    if style.maxClipDurationMs >= 10000:
        mode = (
            'Group related shots into multi-shot clips where natural. Allow sustained single shots.'
            if is_en else '按节奏将相关镜头自然组合成多镜片段，也可保留持续单镜。'
        )
    else:
        mode = 'SHORT-CLIP SINGLE-SHOT MODE: Each clips[] item must contain exactly one shot. Give each shot its own clipId and local audio and blocking.' if is_en else '短片段单镜模式，clips[] 每项 shots 长度必须为 1。每镜单独给出 clipId、本镜声音与落位。'
    clip_mode_rule = f'{mode} {style.minClipDurationMs} <= sum(shots[].durationMs) <= {style.maxClipDurationMs}.'

    template = _SKILL_WHOLE_SCENE_EN if is_en else _SKILL_WHOLE_SCENE_ZH
    system_prompt = continuity_rules(plan.content_locale) + '\n' + template.format(
        scene_id=scene_id,
        aspect_ratio=style.aspectRatio,
        min_clip_sec=min_clip_sec,
        max_clip_sec=max_clip_sec,
        clip_mode_rule=clip_mode_rule,
        example_duration_ms=style.minClipDurationMs,
        start_num=start_num,
        default_l3_id=default_l3_id,
    )

    checklist = _spoken_checklist(source_segments, style)
    speech_ms = sum(part['spokenDurationMs'] for part in checklist)
    min_clips = (speech_ms + style.maxClipDurationMs - 1) // style.maxClipDurationMs
    if checklist:
        speech_budget = (
            f'Return {len(checklist)} spoken shots, one per checklist row, plus silent shots. '
            f'Speech alone needs at least {min_clips} clips. Use fresh sceneBlocking and audioDirection for each.'
            if is_en else f'必须逐条输出 {len(checklist)} 个有台词的镜头，此外另加无声动作镜。'
            f'仅台词至少就需 {min_clips} 个 clips，切勿把整场装成几个超长段。每段独立写 sceneBlocking 和 audioDirection。'
        )
        system_prompt = speech_budget + '\n' + system_prompt
    user_payload: dict[str, Any] = {
        **style.model_dump(include={"stylePreset", "stylePrompt", "maxReferenceImages"}, exclude_none=True),
        'sceneId': scene_id,
        'sceneTitle': scene_title,
        'nextShotStartNumber': start_num,
        'registeredL2Assets': _compact_l2_catalog(l2_assets),
        'batchL3Segments': list(l3_segments),
        'previousShotContinuity': prev_shot_continuity,
        'activeOverlayText': active_overlay_text,
        'mandatorySpokenLinesChecklist': checklist,
        'batchSourceSegments': [
            {'id': s.segment_id, 'kind': s.kind, 'locator': s.locator, 'text': s.text}
            for s in source_segments
        ],
    }
    required = [s.segment_id for s in source_segments if s.kind in {'action', 'dialogue'}]
    if required:
        user_payload['requiredSourceIdsInOrder'] = required
    if continuation_note:
        user_payload['continuationInstruction'] = continuation_note

    user_lead = (
        'Stage this ENTIRE scene once chronologically into Dramatic-Unit Clips:\n'
        if is_en
        else '请按时间顺序一次性编排以下整场戏的多镜戏剧单元片段（每段剧情与每句台词仅编排一次）:\n'
    )
    return (
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_lead + json.dumps(user_payload, ensure_ascii=False, indent=2)},
    )


def build_skill_scene_repair_messages(
    *,
    plan: Any,
    style: DramaStyleSpec,
    l2_assets: Sequence[dict[str, Any]],
    scene_id: str,
    scene_title: str,
    source_segments: Sequence[Any],
    issues: Sequence[str],
    existing_shots: Sequence[dict[str, Any]],
    l3_segments: Sequence[dict[str, Any]] = (),
) -> tuple[dict[str, str], ...]:
    """Build a single targeted whole-scene repair prompt when structural/dialogue defects remain."""
    is_en = plan.content_locale == 'en-US'
    base_sys, _ = build_skill_whole_scene_messages(
        plan=plan,
        style=style,
        l2_assets=l2_assets,
        scene_id=scene_id,
        scene_title=scene_title,
        l3_segments=l3_segments,
        source_segments=source_segments,
    )
    repair_note = (
        'REPAIR PASS: Fix ONLY the listed validation defects while keeping the rest of this scene cohesive, chronological, and free of duplicated dialogue.'
        if is_en
        else '【整场定向修复】请仅修复以下结构或台词问题，保持整场其余镜头连贯流畅、按单遍时序编排、绝不重复编排任何台词。'
    )
    payload = {
        **style.model_dump(include={"stylePreset", "stylePrompt", "maxReferenceImages"}, exclude_none=True),
        'sceneId': scene_id,
        'sceneTitle': scene_title,
        'defectsToFix': list(issues),
        'requiredSourceIdsInOrder': [s.segment_id for s in source_segments if s.kind in {'action', 'dialogue'}],
        'batchL3Segments': list(l3_segments),
        'mandatorySpokenLinesChecklist': _spoken_checklist(source_segments, style),
        'registeredL2Assets': _compact_l2_catalog(l2_assets),
        'sceneSourceSegments': [
            {'id': s.segment_id, 'kind': s.kind, 'locator': s.locator, 'text': s.text}
            for s in source_segments
        ],
        'previousDraftShots': list(existing_shots),
    }
    return (
        {'role': 'system', 'content': f"{base_sys['content']}\n\n{repair_note}"},
        {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False, indent=2)},
    )


def build_skill_single_pass_messages(
    plan: Any,
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
    repair_issues: Sequence[str] = (),
) -> tuple[dict[str, str], ...]:
    """Single-pass Director Skill prompt for compact scripts or structured shot tables."""
    is_en = plan.content_locale == 'en-US'
    min_clip_sec = max(1, int(round(style.minClipDurationMs / 1000.0)))
    max_clip_sec = max(min_clip_sec, int(round(style.maxClipDurationMs / 1000.0)))
    l1 = build_l1_constitution(
        aspect_ratio=style.aspectRatio,
        min_clip_sec=min_clip_sec,
        max_clip_sec=max_clip_sec,
        max_reference_images=style.maxReferenceImages,
        style_preset=style.stylePreset,
        style_prompt=style.stylePrompt,
        target_episode_duration_sec=(
            style.targetEpisodeDurationSec if style.targetEpisodeDurationSec is not None else 90
        ),
        locale=plan.content_locale,
    )
    if plan.input_mode == 'structured_shot_list':
        table_rule = (
            'Preserve every shot row 1:1 with exact number and durationMs.'
            if is_en else '逐行保留原分镜编号和 durationMs。'
        )
    else:
        table_rule = (
            'Follow the source rhythm and medium. Cite every action including silent beats in segmentIds in order. '
            'Never invent listeners. Split speech only as needed at clause boundaries, preserving speakerRef, spacing and punctuation with isContinuation.'
            if is_en else '按原作节奏与风格编排。每镜用 segmentIds 依次引用全部动作，包括无声节拍。不得虚构听者。仅在超限时按分句拆镜，保留说话主体、空格及标点，续镜标 isContinuation。'
        )
    sys_content = appearance_rules(plan.content_locale) + '\n' + continuity_rules(plan.content_locale) + '\n' + (
        (
            'You are an executive Short-Drama Film Director. Output ONE complete JSON storyboard (`assets`, `l3Segments`, `scenes` with `clips` or `shots`). '
            'STRICT LANGUAGE LOCK: Write EVERY human-readable field 100% in English with ZERO Chinese characters.\n'
            f'Aspect `{style.aspectRatio}` · Clip bounds `[{min_clip_sec}s, {max_clip_sec}s]` · Target `{l1.targetEpisodeDurationSec}s`.\n'
            f'- {table_rule}\n'
            '- Pure visual scene names (no `Scene 1-1` prefix), concrete `baseStateLabel`, recurring foreground groups with `isEnsemble: true`, causal state gating (`stateEffectiveShots`), 4+5 `sceneBlocking`, separate static opening `firstFrame` (no movement or outcome), motion-only `actionAndLanding`, flowing `shotProse` (speech only in dialogueSpec.line), layered `audioDirection` (`No BGM, no burned-in subtitles;`), and 100% `seg_xxx` + verbatim dialogue coverage.\n'
            'Return ONLY a single valid JSON object (no markdown fences) with keys: `episodeId`, `title`, `overview`, `assets`, `l3Segments`, `scenes`.'
        )
        if is_en
        else (
            '你是资深短剧总导演，请一次输出完整 JSON 分镜（含 `assets`、`l3Segments`、`scenes`）。所有可读字段必须 100% 使用简体中文。\n'
            f'画幅 `{style.aspectRatio}` · 单段时长 `[{min_clip_sec}s, {max_clip_sec}s]` · 目标时长 `{l1.targetEpisodeDurationSec}s`。\n'
            f'- {table_rule}\n'
            '- 纯视觉空间名（不含 `场 1-1` 前缀）、具体外观态 `baseStateLabel`、常驻群像 `isEnsemble: true`、因果状态门控（严禁剧透后段态）、4+5 导演级 `sceneBlocking`、独立的零时刻静态构图 `firstFrame`（不含运动或结果）、后续动作 `actionAndLanding`、画面变化 `shotProse`（台词只放 dialogueSpec.line）、分层 `audioDirection`（`禁 BGM、禁字幕；` 开头）、100% `seg_xxx` 覆盖与原话逐字一次编排。\n'
            '仅输出单个合法 JSON 对象（不要 Markdown 代码块），顶层键：`episodeId`、`title`、`overview`、`assets`、`l3Segments`、`scenes`。'
        )
    )
    payload: dict[str, Any] = {
        **style.model_dump(include={"stylePreset", "stylePrompt", "maxReferenceImages"}, exclude_none=True),
        'inputMode': plan.input_mode,
        'requestedTitle': (explicit_title or '').strip() or plan.inferred_title or plan.stem_title,
        'aspectRatio': style.aspectRatio,
        'knownCharacterHints': [
            {'name': name, **({'bio': bio} if bio else {})}
            for name, bio in plan.character_hints.items()
        ],
        'knownPropHints': [
            {'name': name, **({'note': note} if note else {})}
            for name, note in plan.prop_hints.items()
        ],
        'segments': [
            {
                'id': seg.segment_id,
                'kind': seg.kind,
                'locator': seg.locator,
                **({'shotNumber': seg.shot_number_hint} if seg.shot_number_hint else {}),
                **({'durationMs': seg.explicit_duration_ms} if seg.explicit_duration_ms else {}),
                'text': seg.text,
            }
            for seg in plan.segments
        ],
    }
    if repair_issues:
        payload['repairDefects'] = list(repair_issues)
    user_lead = (
        'Break down the following anchored screenplay into a complete JSON storyboard:\n'
        if is_en
        else '请将以下锚定剧本拆解为完整的 JSON 分镜稿:\n'
    )
    return (
        {'role': 'system', 'content': sys_content},
        {'role': 'user', 'content': user_lead + json.dumps(payload, ensure_ascii=False, indent=2)},
    )
