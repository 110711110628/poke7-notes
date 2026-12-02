# Poke6 显示/触摸链路截流可行性验证（2026-11-27）

> 目标：验证"Poke7 当算力主机 + 彩屏当 16:9 显示/输入端"能否用**机器码截流**实现（零编码）

## 结论：★★ 完全可行，且全部在用户态，无需内核模块 ★★

---

## 1. 显示侧：EPD 写通道是 FIFO

```
★ /dev/onyx/epdc-listener   ← 命名管道（FIFO），不是 ioctl 设备
  libonyx_epd_listener.so (29320B) 的关键字符串：
    "Could not open fifo: %s %s"
    "from poll loop."
    "read data size  %d"
    "touch reader closeDevice fd %d"
  EpdListener::openDevice(path) → open(path, O_RDWR)   ← 反汇编确认
  EpdListener::readEpdEventLoopImpl(path, fd, cb, cb2, cb3) → poll() + read()
```
**数据流**：
```
App 渲染 → SurfaceFlinger → EPD HAL → 用户态 libonyx_epd_listener.so
   → write() 到 FIFO → 内核 EPD 驱动 → 波形 → 面板
★ 截流点：write() 之前（用户态，可 LD_PRELOAD 或改 so）
```

## 2. ★ 关键：灰度/波形转换也在用户态

```
libonyx_epd_listener.so 导出符号：
  ColorUtils::gray(int) / white / red / green / blue / argb
  ColorUtils::toRed / toGreen / toBlue / toWhite
  DeviceUtils::calculate(int) / calculateCount(bool) / random(int,int)
  EpdListener::setup / openDevice / closeDevice / processEpdEvent
  EpdListener::readEpdEventLoop / readEpdEventLoopImpl
  EpdListener::notifyFd / isFdValid / setRunning / enableDebug
★ 彩色 → 灰度 → 波形选择 全在用户态 lib 里
★ 意味着从更上游（framebuffer）取彩色像素完全可行
```

## 3. ★ 框架层有官方 EPD hook 机制（framework.jar）

```
android/onyx/optimization/EpdEventListener  （framework.jar classes2.dex）
  nativeStart / nativeStop / nativeIsValid / nativeDebug
  EpdEventListener$Callback  → onEpdEvent
android/onyx/optimization/filter/debounce/EpdcUpdateDebounceWithDelay

★ hook 相关 API（任何 App 可用）：
  isHookEpdc / isHookEpdcUpdateMode
  epdcHookUpdateMessage          ← 拦截 EPD 更新消息
  sendEpdcHookBroadcast          ← 广播通知
  HOOK_EPDC_DEFAULT
  MSG_EPDC_UPDATE / onEpdcUpdate
  TRANSFER_EPDC                  ← ★ EPD 数据传递
  MAP_EPD_TO_VIEW / GET_EPD_TO_VIEW_MATRIX   ← 面板坐标↔视图坐标
  GET_EPD_WIDTH / GET_EPD_HEIGHT / GET_EPD_TURBO / SET_EPD_TURBO
  EPDC_FLAG_HANDWRITE_GU         ← 手写加速模式
```

## 4. 显示栈是标准 AOSP（不是 BOOX 私有）

```
system/lib64:
  android.hardware.drm@1.0~1.3.so                ← 标准 DRM HAL
  android.hardware.graphics.composer@2.1~2.4.so  ← 标准 Composer2
  libSurfaceFlingerProp.so
system/bin: surfaceflinger / drmserver
vendor: 标准高通栈（com.qti.* / com.dsi.*）
★ 内核是 stripped（无 kallsyms 符号）
★ Poke6 用 AOSP DRM → 截流点标准化（DRM render node / fbdev）
```

## 5. 触摸侧：标准 /dev/input/event*

```
system/lib64: libinput.so / libinputflinger.so / libinputreader.so / libinputservice.so
              android.hardware.input.classifier@1.0.so / libjni_ts_calibrate.so
system/bin:  getevent / sendevent / input / touch
★ 触摸走标准 input 协议（struct input_event）
★ 截流：读 /dev/input/eventX（对应彩屏屏的触摸坐标 → 转发到 Poke7）
★ Poke6 有 Wacom 手写驱动（/sys/wacom_ts/caldata）+ Hanvon EMTP
★ 校准数据在 /onyxconfig/pointercal，TouchMisc.sh 负责写入驱动
```

## 6. 波形库

```
/root/fw/epd_dump/eink_waveform.wbf  (484941B)
★ 波形库在固件里 → Poke7 也有（Poke7_4.2.3 固件已下载，解密后可得）
```

---

## 三处截流点总结

| # | 方向 | 位置 | 拿到什么 | 难度 |
|---|---|---|---|---|
| **①** | 显示 | `write()` 到 `/dev/onyx/epdc-listener` 之前 | 面板将显示的帧（★ 可能已是灰度） | ★ 低（LD_PRELOAD） |
| **②** | 显示（更上游） | SurfaceFlinger→HWC 或 DRM render node | ★ 彩色原始像素 | ★★ 中 |
| **③** | 触摸 | `/dev/input/event*` | 触摸/笔事件坐标 | ★ 低（直接读或 uinput 注入） |

## 建议实施路径

```
阶段 1（无需 Poke7，用 Poke6 验证）：
  1. 写一个 LD_PRELOAD 库拦截 write() 到 epdc-listener 的数据
     → 打印数据长度与前若干字节 → 确认数据格式（灰度/彩色/索引色）
  2. 若已是灰度 → 改从更上游取彩色（阶段 2）
  3. 彩屏端写接收端：收数据 → 写自己的 framebuffer

阶段 2（若有彩色帧）：
  → 直接零编码 UDP 传输（NV12 或 RGB565）
  → 彩屏 GPU 直接上屏，延迟 <10ms

阶段 3（触摸）：
  → 彩屏读自己的 /dev/input/event → 转成 Poke7 坐标 → Poke7 用 uinput 注入
  ★ 或反过来：Poke7 的触摸转发到彩屏（做副屏交互）
```

## 未验证项（需要真机）
- [ ] write() 到 FIFO 的数据格式（灰度索引？8bit 灰度？RGB？）
- [ ] 帧尺寸与屏幕分辨率映射（GET_EPD_WIDTH/HEIGHT）
- [ ] 彩屏端写 framebuffer 的可行性（16:9 LCD 的 fbdev 路径）
- [ ] Poke7 与 Poke6 的 so 差异（同平台，但 Poke7 是新代 so）
