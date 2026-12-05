export const cameraMoves = {
  "cameraMove.geometryFit": "适配场景",
  "cameraMove.geometryStale": "草稿无效。画面保留上次有效场景；请使用控制修正草稿后再预览或应用。",
  "cameraMove.geometryControls": "草稿相机几何控制",
  "cameraMove.geometryEndpoint": "草稿几何端点",
  "cameraMove.geometryCamera": "移动草稿相机",
  "cameraMove.geometryTarget": "移动草稿目标",
  "cameraMove.geometryHint": "选择相机或目标，再拖动世界 X/Y/Z 轴箭头。聚焦视图后，左右键调整 X、上下键调整 Y、Page Up/Down 调整 Z（0.1 米；按住 Shift：0.01 米）。调整会返回运镜起点，应用前仅保留在草稿中；数值字段编辑相同端点。",

  "cameraMove.unit.m": "米",
  "cameraMove.unit.deg": "度",
  "cameraMove.parameterRange": "允许范围：{min}–{max} {unit}。",
  "cameraMove.reviewClearsAlignment": "审查使用已保存的动画，并清除待应用的相邻运镜对齐；替换后请明确对齐仍不连续的接缝。",
  "cameraMove.seams": "相机接缝不连续",
  "cameraMove.alignDisclosure": "对齐只修改所选运镜控制的起始构图、滚转基准上方向或滑动变焦锚点／视场角。应用时重新验证全部接缝，并将明确选择的运镜一起保存为一次可撤销编辑。未选择的相邻运镜和手动曲线保持原样。",
  "cameraMove.seamDetail": "{clip} · {time} 秒 · {channel}：存储值 {actual}；所需值 {expected}（各分量容差 0.000001）。",
  "cameraMove.align": "将 {clip} 对齐前序姿态",
  "cameraMove.transitionGuidance": "如需保留两种构图，请通过可编辑的相机关键帧另行创作过渡。移除冲突运镜，或在转换功能可用时转为关键帧，再明确连接两端。移动或伸缩不会重新捕获构图。",
  "cameraMove.alignedNeighbors": "同时应用已明确对齐的运镜：{clips}。应用前会重新检查全部接缝。",
  "cameraMove.dolly-zoom": "滑动变焦",
  "cameraMove.anchor": "固定构图锚点（{unit}）",
  "cameraMove.dollyHint":
    "控制位置、目标和垂直视场角。固定世界锚点即光轴上的起始目标；修改锚点也会修改该目标。正位移朝向锚点，负位移远离锚点。视场角联动维持锚点平面的表观尺度，其他深度的透视会改变。锚点为固定点，不跟踪主体。上方向与静态滚转保持独立。",
  "cameraMove.dollyRange":
    "有符号位移：{min} 至 −{minMagnitude} {unit}或 {minMagnitude} 至 {max} {unit}。全程须停留在锚点前，保留足够数值分离度和非共线上方向，垂直视场角保持 1–179°。时长与缓动共同控制位移及镜头。",
  "cameraMove.coupledLens":
    "联动垂直视场角：{start}° → {end}°（focalLength 存储值为角度）。",

  "cameraMove.roll": "滚转",
  "cameraMove.rollHint":
    "仅控制上方向通道。角度 {min}–{max}{unit} 绕实际视线的反方向旋转捕获的上方向，正方向与静态倾斜一致。随后叠加机位静态倾斜：水平视线下，动态 30° + 静态 15° = 45°。位置、目标与镜头保持独立，时长与缓动控制进度。拒绝零向量、共线或无法证明安全的视线与上方向路径，包括终点保持；必要时简化独立动画。",
  "cameraMove.pan-left": "向左摇摄",
  "cameraMove.pan-right": "向右摇摄",
  "cameraMove.tilt": "俯仰",
  "cameraMove.angle": "视线转角（{unit}）",
  "cameraMove.tiltDirection": "俯仰方向",
  "cameraMove.up": "向上",
  "cameraMove.down": "向下",
  "cameraMove.angularHint":
    "仅控制目标通道。左右摇摄以起始视线为准绕世界 Y 轴转动；俯仰绕捕获的水平右轴向上或向下转动。位置和镜头独立：编辑位置也会平移旋转后的目标偏移，不跟踪主体。",
  "cameraMove.angularUp":
    "全程旋转不得出现零向量或上方向与视线共线；动画上方向按关键帧向量锥保守校验。若被拒绝，请调整上方向关键帧或起始目标。",

  "cameraMove.orientationHint":
    "静态上方向检查整个扫角。动态上方向采用保守验证：保持共同竖直方向，竖直分量需足以匹配视线仰角。零向量、共线或无法证明安全的姿态路径会被拒绝；滚转需要捕获的非零上方向；独立视线全程（含终点保持）须可证明安全，必要时简化位置和目标动画。",
  "cameraMove.spiral-rise": "螺旋上升",
  "cameraMove.height": "高度变化（{unit}）",
  "cameraMove.spiralHint":
    "螺旋上升让相机与捕获的目标一起旋转，并沿世界 Y 轴等量升高；世界中心保持固定，不会跟踪主体。",

  "cameraMove.orbitDirection": "环绕方向",
  "cameraMove.orbit": "环绕",
  "cameraMove.half-arc": "半弧",
  "cameraMove.center": "固定世界中心（{unit}）",
  "cameraMove.clockwise": "顺时针",
  "cameraMove.counterclockwise": "逆时针",
  "cameraMove.sweep": "扫角（{unit}）",
  "cameraMove.orbitHint":
    "相机与起始目标一起绕世界 Y 轴旋转。中心只捕获一次，修改目标不会改变中心。从 +Y 方向看，顺时针从 +Z 转向 +X。偏移目标保持起始构图关系，镜头与上方向通道独立。",

  "cameraMove.lateral": "横移",
  "cameraMove.rise": "上升",
  "cameraMove.descend": "下降",
  "cameraMove.viewingPolicy": "视线策略",
  "cameraMove.fixed-target": "固定世界目标",
  "cameraMove.parallel-sightline": "平行视线",
  "cameraMove.direction": "横移方向",
  "cameraMove.left": "左",
  "cameraMove.right": "右",
  "cameraMove.translationHint":
    "横移沿起始水平视线的左或右方向；升降沿世界 Y 轴。固定目标保持捕获的世界点，平行视线等量平移相机与目标。两种策略均控制位置和目标；镜头与上方向保持独立。",
  "cameraMove.amplitude": "移动距离快捷项",

  "cameraMove.push-in": "推近",
  "cameraMove.pull-out": "拉远",
  "cameraMove.title": "相机运镜",
  "cameraMove.choose": "请选择目标相机",
  "cameraMove.target": "目标相机",
  "cameraMove.distance": "移动距离（{unit}）",
  "cameraMove.start": "开始（秒）",
  "cameraMove.duration": "时长（秒）",
  "cameraMove.preview": "临时预览",
  "cameraMove.apply": "应用运镜",
  "cameraMove.cancel": "取消",
  "cameraMove.edit": "编辑运镜",
  "cameraMove.convert": "将已保存运镜转换为关键帧",
  "cameraMove.convertDisclosure": "将已保存运镜及其受控通道保持段转换为可编辑的普通关键帧，不包含未保存的配方修改。撤销可恢复原运镜。",
  "cameraMove.appliedDraftRetained": "操作已应用到项目；本地草稿已保留。请先下载草稿的舞台 JSON。关闭会丢弃此本地草稿；重新打开导演台可查看已确认的工程。",
  "cameraMove.downloadDraft": "下载保留的草稿 JSON",
  "cameraMove.inspectConfirmed": "关闭以查看已确认工程",
  "cameraMove.converted": "运镜已转换，可直接编辑普通通道关键帧。",
  "cameraMove.delete": "删除运镜",
  "cameraMove.easing": "缓动",
  "cameraMove.linear": "线性",
  "cameraMove.ease": "缓入缓出",
  "cameraMove.resample": "重新采样起始构图",
  "cameraMove.resampleHint":
    "更改开始时间保留原起始构图；重新采样会替换构图调整。",
  "cameraMove.scene": "场景与运动路径",
  "cameraMove.camera": "目标相机画面",
  "cameraMove.play": "播放预览",
  "cameraMove.pause": "暂停预览",
  "cameraMove.time": "预览时间（秒）",
  "cameraMove.unsupported":
    "运镜标识、预设或算法版本不受支持，原工程保持不变。",
  "cameraMove.timing": "运镜需要有效的非负秒数，至少一帧，且在主时间线以内。",
  "cameraMove.overlap": "同一相机的运镜不能重叠。",
  "cameraMove.geometry":
    "请使用有效运镜参数，保持相机与目标全程分离；环绕需要固定中心、非零水平半径、方向及有效扫角。螺旋上升需要正高度。摇摄和俯仰需要有效角度、方向与非垂直视线；所有运镜全程（含终点保持）上方向和视线不得为零或共线。滚转需要捕获的非零上方向；独立视线全程（含终点保持）须可证明安全，必要时简化位置和目标动画。",
  "cameraMove.animation":
    "预设控制的通道已有动画，包括跨区间插值和终点保持。请调整运镜范围，或审查并明确批准替换已披露的动画；未控制的通道仍可编辑。",
  "cameraMove.seam": "运镜接缝或手动动画恢复锚点不连续。请查看时间与通道，明确对齐所选运镜，或用关键帧另行创作过渡。",
  "cameraMove.saved": "运镜已应用",
  "cameraMove.name": "运镜名称",
  "cameraMove.placement": "机位放置",
  "cameraMove.position": "起始位置",
  "cameraMove.lookAt": "起始目标",
  "cameraMove.fov": "起始视野（度）",
  "cameraMove.next": "下一步",
  "cameraMove.back": "上一步",
  "cameraMove.composition": "起始构图",
  "cameraMove.path": "运动路径",
  "cameraMove.timingStep": "时间与预览",
  "cameraMove.close": "关闭运镜预览",
  "cameraMove.steps": "运镜设置步骤",
  "cameraMove.lensIndependent":
    "现有镜头动画保持独立，请在相机视场角通道中编辑。",
  "cameraMove.pickTarget": "捕获对象位置",
  "cameraMove.pickChoose": "选择对象",
  "cameraMove.captureHint":
    "捕获 {time} 秒时的世界坐标。这是固定目标点，不会持续跟踪对象。",
  "cameraMove.useCurrent": "使用主播放头时间",
  "cameraMove.resampleReview": "检查构图替换",
  "cameraMove.resampleBefore": "将替换以下草稿值：",
  "cameraMove.resampleAfter": "替换为采样相机值：",
  "cameraMove.confirmResample": "替换构图",
  "cameraMove.keepComposition": "保留构图",
  "cameraMove.baselineDisclosure":
    "应用编辑后的首段起始构图也会改变运镜前的相机静态构图。现有动画保持不变，后续运镜仍需满足接缝规则。",
  "cameraMove.interval":
    "{name}，{start}–{end} 秒。拖动整体移动；打开后可精确输入时间。",
  "cameraMove.leftTime": "伸缩开始，固定结束（秒）",
  "cameraMove.rightTime": "伸缩结束，固定开始（秒）",
  "cameraMove.snap": "按当前帧率吸附时间",
  "cameraMove.stretchHint":
    "整体移动保持时长；两端伸缩把完整路径映射到新区间，其他内容保持原位。",
  "cameraMove.review": "审查已有动画",
  "cameraMove.reviewing": "正在审查动画…",
  "cameraMove.reviewStale":
    "草稿或文档已变化。请重新审查影响范围，当前草稿已保留。",
  "cameraMove.impact":
    "相机：{camera}。审查版本：{version}。通道：{channels}。完整影响范围：{start}–{end} 秒。",
  "cameraMove.expansion":
    "替换范围扩展到原插值左边界关键帧，并持续到导演台结尾，以精确保留更早的曲线样本并涵盖运镜终点保持。不会调整运镜或分镜时间。",
  "cameraMove.adjustRange": "修改运镜范围",
  "cameraMove.approveReplacement": "替换已披露范围内的动画",
  "cameraMove.replacementUnavailable":
    "替换无法满足其余约束。请修改范围或重新采样起始构图，再审查一次。",
  "cameraMove.channel.position": "位置",
  "cameraMove.channel.target": "观察目标",
  "cameraMove.channel.up": "上方向",
  "cameraMove.channel.focalLength": "垂直视场角",
  "cameraMove.reason.interpolation":
    "实际插值跨越或晚于拟定起点，即使运镜区间内没有关键帧。",
  "cameraMove.reason.boundary_anchor":
    "保留原左边界关键帧及其曲线；替换已披露的后续范围，并记录新的起始锚点。",
  "cameraMove.reason.endpoint_hold":
    "运镜终点保持持续至导演台结尾，并替换这些通道的后续动画。",
  "cameraMove.reason.starting_composition":
    "显式修改起始构图也会影响前段，因此披露范围从零开始。",
  "cameraMove.reviewDraftHint":
    "审查使用已保存动画。其他待保存的导演台修改可随应用原子提交；若相机或曲线修改与审查依据不同，请先保存这些修改再审查。",
  "cameraMove.visibility.all": "在分镜中全部可见",
  "cameraMove.visibility.partial": "在分镜中部分可见",
  "cameraMove.visibility.never": "在分镜中从未可见",
  "cameraMove.absoluteTimeHint": "运镜按舞台绝对时间运行，即使当前选用其他相机。切镜编辑不会重定时运镜；固定相机输出使用所选相机。",
} as const;
