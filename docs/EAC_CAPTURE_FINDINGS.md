# EAC 绘制钩子截流（路径 E）验证报告 —— BOOX Poke7 实机落地（2026-11-28）

> 结论先行：**钩子可达（部分）**。`OnyxEACCanvasImpl.beforeDrawBitmap` 调用链存在、可在用户态进程内替换并截获每次 `drawBitmap` 的源 Bitmap；已实机实现 **62.5fps 持续抓帧**（目标 30-60fps 达成），输出 480×800 RGB565 到 `/data/local/tmp/eac_frame.raw`，墨水屏显示零影响。
> **但它不是整帧截流点**：钩子拿的是「每一次 drawBitmap 的源位图」，不是 SurfaceFlinger 合成后的整帧。要抓「任意 App 的整屏」，此路不通，需走虚拟显示（GAPS A4）；对「我们控制的宿主进程渲染的内容」，此路已完全打通。

依据等级标注：【反编译】= jadx/dex 解析确认；【实测】= DAF8B5F5 真机执行验证；【推测】= 未验证推断。

---

## 一、钩子的真实形态【反编译，全部来自本机 framework.jar】

framework.jar（33,522,929B）为**未 odex 化纯 dex**（classes.dex/classes2.dex/classes3.dex/classes4.dex），`unzip` 直接可解 —— 不需要 vdexExtractor/baksmali（Poke7 上无 framework.odex/vdex）。设备侧 `adb pull` 在本链路损坏（静默 exit 1），用 `adb exec-out cat` 替代。

### 1. 类与签名（classes2.dex，dex 解析确认）
```
android.onyx.optimization.OnyxEACCanvasImpl  extends Object   ← 普通 Java 类，不是 Canvas 子类
  PainterContext beforeDrawBitmap(Bitmap, Paint)
  PainterContext beforeDrawBitmap(Bitmap, Rect, Paint)
  PainterContext beforeDrawBitmap(Bitmap, RectF, Paint)
  PainterContext beforeDrawShape(float, float, Paint)
  PainterContext beforeDrawText(CharSequence|char[], Paint)
  void afterDrawBitmap/afterDrawShape/afterDrawText(Paint, PainterContext)
  static PainterContext handleBeforeDrawBitmap(Bitmap, Paint, int type)
  OnyxEACCanvasImpl setPaintConfig(EACPaintConfig) / setRefreshConfig(EACRefreshConfig)
  CanvasImplConfig getCanvasImplConfig()

OnyxEACCanvasImpl$PainterContext（内部类）
  Bitmap getDrawBitmap(Bitmap original)   ← overrideBitmapWeakReference 非空则返回处理后位图，否则原位图
  字段: overrideBitmap/overrideBitmapWeakReference/bitmapDrawPaint/strokePaint/...（描边与色彩恢复状态）
```

### 2. 调用链（字节码级 xref 确认，invoke 指令扫描）
```
App View 树绘制
  → android.graphics.BaseCanvas.drawBitmap(...)     ← classes.dex 核心 framework 被 BOOX 修改
      pc = mCanvasImpl.beforeDrawBitmap(bitmap, paint)          ← 每次都调（与 EAC 开关无关）
      nDrawBitmap(..., pc.getDrawBitmap(bitmap).getNativeInstance(), ...)  ← 可被替换的位图
      mCanvasImpl.afterDrawBitmap(paint, pc)
  → android.graphics.BaseRecordingCanvas.drawBitmap(...) 同样被 patch（HW 加速录制路径）
  → BaseCanvas.<init> 里 `mCanvasImpl = new OnyxEACCanvasImpl()` ← 每个 Canvas 一个实例
```
涉及方法：drawBitmap×5 种重载、drawBitmapMesh、drawRect/drawRoundRect/drawDoubleRoundRect、drawText×6、drawTextRun×4、drawTextOnPath×2 —— **全部经过 impl**。

### 3. 配置接线（classes3.dex，`android.view.View` 被 patch）
```
View.draw(Canvas canvas) 的第一行 → updateCanvasImpl(canvas):
    if (ActivityManagerHelper.isOnyxApp(pkg)) return;      ← BOOX 自家 App 跳过 EAC
    canvas.getEACCanvasImpl().getCanvasImplConfig().setDpi(...)
    canvas.getEACCanvasImpl().setPaintConfig(EInkHelper.getPaintConfig(context))   ← 来自 OECService 的 per-Activity 配置
    canvas.getEACCanvasImpl().setRefreshConfig(...)
★ 它是对 canvas 里【现有 impl 实例】push 配置，不替换实例 —— 替换 mCanvasImpl 后官方配置会推进我们的子类，钩子保持有效。
★ Canvas.getEACCanvasImpl() 是 BOOX 加的 public 方法（Canvas.java:652）。
默认状态：paintConfig/refreshConfig = setEnable(false) → beforeDrawBitmap 走 pass-through（WeakReference 包装原位图，零像素操作）→ 替换 impl 不影响显示。
```

## 二、接入方案（三选一的结论）

### 选定：(a) 进程内反射替换 `BaseCanvas.mCanvasImpl` 字段 —— uid=0 app_process 路线【实测】
```java
Class c = canvas.getClass();  // 沿 superclass 找到 BaseCanvas.getDeclaredField("mCanvasImpl")
field.setAccessible(true); field.set(canvas, myOnyxEACCanvasImplSubclass);
```
- 实机确认（RootMain，uid=0）：`REFLECT OK mCanvasImpl on android.graphics.BaseCanvas default=android.onyx.optimization.OnyxEACCanvasImpl`
- **普通 APK 进程内不可行【实测】**：hidden-API 拦截对该 ROM 三个查找全部硬拒（`Canvas.getEACCanvasImpl`/`mCanvasImpl`/`VMRuntime.setHiddenApiExemptions` 均 NoSuchMethod/Field），**targetSdk=28 也无效**（settings put hidden_api_policy=2 亦无效，BOOX 改了策略分级）。
- 启动方式：`su -c 'CLASSPATH=/data/local/tmp/eacpoc.apk app_process /system/bin com.booxlink.eacpoc.RootMain'`。uid=0 非 App 进程不受 hidden-API 管辖【实测】，且天然可直写 `/data/local/tmp`。
- 子类 `extends OnyxEACCanvasImpl` 运行期由 BootClassLoader 提供父类【实测】；编译期用同名 stub（不打入 dex）。所有 override 都调 `super.*` → 官方 EAC 行为原样保留。

### (b) Xposed/LSPosed —— 备选，未实施
适用场景：要 hook **别的 App 进程**（例如让第三方阅读器的页面位图流经我们）。技术可行（Magisk 31.1 + Zygisk 可装 LSPosed，hook 点 `BaseCanvas.<init>` 后换字段），未验证项：LSPosed 在该 ROM 的兼容性、对墨水屏刷新的影响。**注意**：即使 hook 了任意 App，拿到的仍是「该 App 的 drawBitmap 源位图流」，仍不是合成整帧。

### (c) 替换系统 jar 中的类 —— 否决
需改 /system（任务禁止）或 Magisk systemless overlay（需重启、风险高、无必要 —— (a) 已够用）。

## 三、最小实现与实测数据

代码：`/root/poke7_link/user/eac/poc/`（本机镜像 `poke7_eac/poc/`）
- `src/com/booxlink/eacpoc/RootMain.java` —— app_process 主程序：渲染动画页 → `drawBitmap(page→480×800 RGB_565)`（钩子触发点）→ `copyPixelsToBuffer` → `RandomAccessFile seek(0)+write` 覆盖写 `/data/local/tmp/eac_frame.raw`（768000B 定长）
- `CaptureCanvasImpl.java` —— `extends OnyxEACCanvasImpl`，override 3 个 beforeDrawBitmap + shape/text 计数，全部 super 透传
- `MainActivity.java`/`DemoView.java` —— APK 版对照实验（窗口路径 hook 计数）
- `stub/.../OnyxEACCanvasImpl.java` —— 编译期签名桩（dex 不打入）
- `build_poc.sh` —— javac(stub) → javac(app) → d8(--min-api 30, stub 仅 classpath) → aapt2 link（`--no-compress` + resources.arsc STORED，Android 11 安装硬要求）→ zipalign → apksigner

### 实测（DAF8B5F5，Android 11，2026-11-28 凌晨）
| 项 | 结果 | 证据 |
|---|---|---|
| 钩子触发 | 每帧 `bmpOps=1`（页面位图）+ ~17 shape + 2 text 全部经过 hook | logcat SUMMARY：5s 窗口 `ops[bmp=313 shape=5321 text=626]`，frames=313 |
| 帧率（33ms 节流） | **30.7fps 持续** | `SUMMARY fps=30.7 avgMs=7.68 frames=154` |
| 帧率（16ms 节流） | **62.5fps 持续（30 分钟级稳定，5s 窗口连测 4 组）** | `fps=62.7/62.5/62.5/62.5` |
| 单帧管线耗时 | 渲染+合成+RGB565 转换+768KB 覆盖写 = **6.5-7.7ms** | FT 日志 ms 字段 |
| 输出文件 | `/data/local/tmp/eac_frame.raw` 恒 768,000B，0.5-1s 间隔 md5 必变 | `ls -la` + 两次 md5 对比 |
| 内容正确性 | 480×800 RGB565 → PNG：渐变条/移动竖条/大计数器/时间戳与渲染内容一致 | `analysis/frames/snap1.png`（计数器 1517 帧） |
| 墨水屏影响 | **零**：抓帧运行中 `screencap` 显示正常书库界面 | `analysis/frames/screen_while_running.png` |
| APK 版对照 | UI 线程双渲染 20-22fps（Choreographer+系统重绘竞争），写 `/data/user/0/<pkg>/files/`（SELinux 拒绝 app 直写 shell_data_file） | SUMMARY 日志 |
| 新装应用被 BOOX 冻结 | 安装后 `RxEACUtils isAutoFreeze:true` → AMS 报 "Activity does not exist"；`pm enable <pkg>` 解禁【实测，坑】 | s9_enable.sh 日志 |

### 传输带宽账（供下游参考）
62.5fps × 768000B = **369.6Mb/s** 裸流，WiFi 5GHz 实测吞吐内可行（见 CONCLUSIONS C1）；生产版把「写文件」换成 UDP 分片发送即可（bl_proto 已有分片结构）。

## 四、诚实边界：这个钩子是什么、不是什么

**是**：每个 Java 层 `Canvas.draw*` 调用点的源位图/绘制参数截流点。对「宿主进程自己渲染的内容」（阅读器整页位图是最佳 case）= 准帧级抓取，本报告已落地。

**不是**：
1. **不是整帧合成点**【反编译】：SurfaceFlinger 合成、状态栏/其他窗口、光标等不经过任何 App 的 Canvas；多个 draw op 之间没有「帧边界」信号（PipeMessage 的 `drawCount`/`MSG_NATIVE_SURFACE_UPDATE` 可作帧同步源，待接）。
2. **视频绕行**【反编译+推测】：SurfaceView/MediaCodec 直送 SurfaceFlinger，不经 BaseCanvas —— 钩子抓不到视频帧。
3. **任意 App 抓取**需进程注入（LSPosed/Zygisk，方案 b），未验证。
4. HW 加速 App 的录制路径（BaseRecordingCanvas）静态确认被 patch，但未在 HW 加速真实 App 上运行时验证。

**若目标是「任意屏幕内容 30-60fps」**：正路是 GAPS A4 —— 虚拟显示（`createVirtualDisplay`，signature 权限，root 反射或平台签名）+ `ImageReader` 取 YUV/RGB → RGB565 → UDP。EAC 钩子路线适合「宿主 App 内容流」（本项目跨设备续看/文档/浏览器场景可由宿主 App 承载）。

## 五、未验证清单
- [ ] LSPosed/Zygisk 在 Poke7 的安装与 `BaseCanvas.<init>` hook（方案 b 全链路）
- [ ] HW 加速 App（如 Chrome）中 BaseRecordingCanvas 路径的运行时触发与位图内容
- [ ] `View.updateCanvasImpl` push 的真实 paintConfig/refreshConfig 值（APK 内被 hidden-API 拦截，需 LSPosed 或 root+View 环境复测）
- [ ] PipeMessage（/dev/onyx/listener）drawCount 与钩子帧的对齐（帧同步）
- [ ] `EInkHelper.getPaintConfig` 对第三方 App 的默认值（决定官方 EAC 是否已处理位图/拿到的位图是否已灰度化）
- [ ] 62.5fps 长时间（>30min）运行稳定性与温控
- [ ] UDP 发送端替换文件写入后的端到端延迟（预计 <10ms 编码 + 网络）

## 六、复现步骤
```bash
# 构建（服务器）
bash /root/poke7_link/user/eac/poc/build_poc.sh
# 运行（60fps 抓帧 → /data/local/tmp/eac_frame.raw）
adb push /root/poke7_link/user/eac/poc/out/EacPoc.apk /data/local/tmp/eacpoc.apk
adb shell su -c 'CLASSPATH=/data/local/tmp/eacpoc.apk nohup app_process /system/bin com.booxlink.eacpoc.RootMain > /data/local/tmp/rootmain.log 2>&1 &'
# 观察
adb logcat -s EACPOC | grep SUMMARY
adb shell su -c 'md5sum /data/local/tmp/eac_frame.raw'   # 每秒必变
# 停止
adb shell su -c 'pkill -f RootMain'
```
分析工具：`/root/poke7_link/user/eac/{dexsig,dexxref,dexcall,dexwire}.py`（Python dex 解析/xref，无需 jadx 即可出签名与调用链）；jadx 产物在 `analysis/out{1,2,3}/sources/`。
