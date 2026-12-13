"""Application-owned visual directions; no renderer or provider-specific code."""
from copy import deepcopy

VERSION = 'motion-visual-style-v1'
PRESETS = (
    dict(id='pixel', label='像素科普游戏', description='像素图形、有限配色与游戏化节奏。',
         directive='以统一像素颗粒、阶梯轮廓、有限配色和游戏化节奏组织内容，保持标题与说明清晰。'
                   '按实际内容决定图形、布局、入场和退场，不堆叠装饰控件。使用当前字体及受控绘制能力表达像素感；'
                   '不要求外部像素字体、全局低分辨率画布或改变用户指定的输出尺寸。'),
    dict(id='storybook', label='3D 立体纸书', description='纸艺折展、空间层次与克制镜头。',
         directive='以立体纸艺故事书的折展、纸片层次和空间推进组织叙事，保留清楚的视觉主体与阅读停留。'
                   '用已开放的空间平面、编组、旋转、材质和镜头表现翻展；纸面颜色与布局服从内容。'
                   '不要求外部模型、实时三维接触阴影或真实景深，不用大量互不相关的贴纸替代主体动作。'),
    dict(id='editorial', label='极简编辑美学', description='克制排印、非对称留白与清晰层级。',
         directive='采用杂志编辑式的清晰排印、非对称留白、明确阅读顺序与克制强调色，动作服务信息层级。'
                   '未指定配色时可考虑温暖纸色、深色文字与少量陶土色强调，但不将其视为强制配色。'
                   '使用当前字体的字号、字重与间距建立层级，不要求额外衬线字体；避免无关粒子、霓虹与重复装饰。'),
    dict(id='commercial', label='商业发布质感', description='主导视觉、明确揭幕与稳定阅读帧。',
         directive='采用克制有力的商业发布表达：一个阶段突出一个主导视觉，使用有目的的揭幕、尺度变化与完整阅读停留。'
                   '依据素材与主题决定背景和光影，未指定时可考虑深色棚拍感。使用现有光照、渐变和图层效果，'
                   '避免堆叠玻璃卡片与泛滥光晕；不要求实时阴影、反射折射、Bloom 或其他未开放后处理。'),
    dict(id='particles', label='形态粒子汇聚', description='有序粒子运动与明确视觉重心。',
         directive='让有秩序的粒子运动参与主题表达，从分散到聚合、从过程到结果建立明确视觉重心，标题保持清晰和足够停留。'
                   '使用受控空间粒子及已开放的网格、盒体、球体、圆环分布与汇聚动画；可结合独立文字或图片表达主题。'
                   '不要求粒子汇聚成任意文字或 Logo 轮廓、不编写任意 GLSL，不要求真实景深，不用杂乱发光星云填满画面。'),
    dict(id='glitch', label='锐利故障切镜', description='关键节奏点的短暂切片与错位。',
         directive='在有动机的关键节奏点使用短暂、利落的切片、错位或信号中断感，随后让主体与标题稳定落定。'
                   '用已有裁切、变换、显隐等能力组织清晰的入场和转折；保留高对比文字与阅读时间。'
                   '避免持续频闪、长时间抖动和全程噪声，不要求任意着色器或后处理。'),
    dict(id='explainer', label='精准数据科普', description='可信数据、准确比例与过程演示。',
         directive='以准确、清晰的信息关系和过程演示组织科普，使用主次分明的图形、标注、单位与阅读停留。'
                   '有数值时严格依据已提供的数据、单位及口径建立比例；未提供数值时可解释关系或流程，不编造指标。'
                   '使用局部时间推进的路径、计数或图形变化服务理解，避免无意义仪表、厚重卡片和重复文字。'),
)
IDS = ('none', *(item['id'] for item in PRESETS))


def choices():
    return [dict(const='none', title='无预设风格', description='由模型结合内容与素材自主设计。'),
            *[dict(const=p['id'], title=p['label'], description=p['description']) for p in PRESETS]]


def freeze(identity):
    if identity == 'none':return None
    preset = next(p for p in PRESETS if p['id'] == identity)
    return deepcopy(dict(id=identity, version=VERSION, directive=preset['directive']))
