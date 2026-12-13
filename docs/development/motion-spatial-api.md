# 受控空间动效调用

空间绘制与[二维调用](motion-drawing-api.md)共用 MotionBundle、编译器和绘制入口。`formatVersion: 1` 与现有 `rendererVersion: "motion-2d-v1"` 包标识保留；能力由 `motion-spatial-v1` 策略明确声明，不按平台选择不同解释器。

含 `viewport` 的包必须增加根字段 `spatialPolicy`，完整固定当前公共 `SpatialPolicy`；纯二维包无需该字段。策略含 Three.js `0.187.0`、应用粒子算法 `motion-particles-v1`、颜色流程及预算。编译后的程序和生成任务也固定策略。源码仍仅接受 `export default function motion(api) { … }` 中有界 JSON 字面量调用，模型不能提交可执行 JavaScript 或 GLSL。

## 视口与对象

`api.viewport(layerId, cameraSpec)` 将一个现有公共叶图层登记为三维视口。视口相机及内部对象共同绘制为透明画面，再按当前二维图层顺序合成。不同视口不共享深度；同一视口内部对象不是独立编辑轨道。视口整体继续使用原有位置、缩放、旋转、出现时间、裁剪及编组语义。

透视相机示例：

```json
{"projection":"perspective","position":[0,0,12],"target":[0,0,0],"up":[0,1,0],"near":0.1,"far":100,"fov":45}
```

正交相机用 `projection: "orthographic"` 与 `height` 代替 `fov`。坐标为右手系，X 右、Y 上、正 Z 朝默认相机；尺寸使用世界单位。旋转声明为度，固定 Euler XYZ 次序。相机宽高比来自逻辑视口，不随预览取整尺寸变化。相机方向、up 和裁切范围必须合法；相机动画的全部整数源帧也会检查退化情况。

`api.object(layerId, objectId, spec)` 登记内部对象。ID 在所属视口内唯一，`camera` 为保留目标。公共类型为 `SpatialObject`，按 `kind` 判别，未知字段拒绝。

| kind | 声明内容 |
| --- | --- |
| group | `parentId` 与 `pose`，作为内部变换组 |
| plane／mesh | `parentId`、`pose`、`geometry`、`material` |
| light | `parentId`、`pose`、`type`、`color`、`intensity`；环境光或朝世界原点的方向光 |
| points／shader | `parentId`、`pose`、数量、种子、起始／目标分布、行为、幅度、频率、速度、点大小、颜色及透明度 |

`pose` 完整包含 `position: [x,y,z]`、`rotation: [x,y,z]`、`scale`。父对象只能是同一视口中的 group，不能悬空或成环。灯光只使用位置，旋转固定 `[0,0,0]`、缩放固定 `1`。

几何体允许 plane、box、sphere、cylinder、cone、torus、knot、orbit；完整声明 `type`、三维 `size`、整数 `segments`。细分为 8–64。轨道线宽由 WebGL 基础线条能力决定，不承诺任意粗线；轨道线仅允许无纹理基础材质。

材质完整包含 `type: basic|standard`、`color`、`opacity`、`roughness`、`metalness`、`emissive`、`texture`。standard 需要显式灯光；首版无阴影贴图、环境贴图、反射折射、Bloom 或任意后处理。

`texture` 为 null、固定图片资源别名或受控 `SpatialSurface`。表面完整包含 width、height、calls，每条调用包含 op 和 args；只支持 rect／oval／text／line／image，参数为对应二维调用去掉 layerId，只接受纯色。每表面最多 32 条调用。应用在准备阶段绘制纹理，固定字体、字重和图片方向；不捕获 DOM，也不支持纹理内逐帧动画。

## 粒子与动画

粒子完整数据示例见 固定样片脚本。分布为 grid／box／sphere／ring，包含三维 size；行为为 static／wave／orbit／assemble。wave 按源时间在 Y 方向波动，orbit 绕内部 Y 轴旋转，assemble 根据 progress 插值两个固定分布。种子和索引确定随机值，不累计前帧状态。

Points 使用 CPU 求值和 PointsMaterial，Shader 使用应用持有的固定 GLSL 与 uniforms。两者都是 THREE.Points，均按逻辑大小映射实际输出尺寸；默认绘制缓冲区与离屏目标同步尺寸，避免 PointsMaterial 使用默认高度导致粒子变小。超出设备最大点尺寸时报错，不静默减少粒子或改变正式尺寸。

亚像素软点使用至少 2 像素的绘制支持，并按投影面积衰减 Alpha；PointsMaterial 的调整也由应用持有，不接受模型 Shader 源码。小尺寸验收比较积分覆盖率，避免以峰值像素代替整体亮度或让单像素软边采样消失。

`api.spatial(layerId, targetId, property, from, to, startFrame, endFrame, ease)` 为八参数调用：

- 相机目标为 camera：position、target 使用三维数组；透视相机还允许 fov，正交允许 height。
- 内部组和几何体允许 position、rotation、scale；灯光仅允许 position。
- 非组、非灯光对象允许 opacity；粒子还允许 progress、brightness、size。

时间沿用视口图层的源帧。多段顺序、间隙保持、边界跳变、缓动与二维 tween 相同；同目标同属性不能重叠。整体裁剪不重写内部动画，整体变换在最终透明画面上执行。普通 tween 的 progress 不控制视口内部。

## 预算与生命周期

公共图层和编组合计仍为 128；每分镜最多 8 个视口、同时活跃最多 4 个，内部对象与内部组另计最多 128。每粒子系统最多 8192 点，合计 16384；三角形按实例累加最多 200000，每几何体上限 32768；每视口最多 4 盏灯。

单纹理各轴最多 4096，固定资源继续受现有字节、解码像素和指纹检查约束。GPU 估算总预算 256 MiB、纹理子预算 128 MiB；包括几何、纹理、默认缓冲、目标颜色／深度和合成画面的保守估算。每个绘制目标最多 8,294,400 像素。源码、完整包、调用和二维／空间动画合计上限仍为 65,536 字符、1 MiB、512 条和 256 段。

网页绘制资源池最多同时持有两个空间会话，等待者不分配 WebGL，可取消。每个绘制实例只建一个 WebGL 上下文，多视口顺序使用。上下文丢失后最多从相同输入自动重建一次；再次丢失明确报错。关闭、取消和版本切换释放几何体、材质、纹理、目标、读回数据及事件监听。

## 颜色与一致性

统一线性 RGBA8 目标，读回后翻转 Y、去预乘并转为 straight-alpha sRGB，再与二维画面合成。透明像素 RGB 清零。此格式有量化精度边界：很暗的半透明通道可能在转回 sRGB 后偏差超过几个字节，颜色测试按线性 8 位误差核对，不声称任意低亮度通道逐字节无损。

同一图形环境与分辨率的目标帧重复求值、逆序求值和上下文重建应可复现。跨设备和预览缩放采用构图、Alpha、结构及有界像素误差比较，不要求所有 PNG 或 MP4 哈希相同。复杂透明物体穿插仍受普通透明排序限制，首版不开放任意混合方程。

生成任务固定空间策略、参数、资源和创作基础；检查证据绑定最终候选与配置。历史快照中的提示词／能力版本按冻结事实读取，不能通过当前工厂重建后要求历史字段变化。需要继续请求模型时检查当前生成能力，不匹配则停止请求；没有旧解释器、自动重发或自动改写历史的分支。
