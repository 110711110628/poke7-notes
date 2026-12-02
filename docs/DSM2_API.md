# 大神码 2.0（BOOX EAC）API 全景 —— Poke6 固件逆向（2026-11-27）

> Poke6 = Poke7 同平台（高通 Kamorta）。以下 API 面同样适用于 Poke7。

## 一、官方 API 三层架构

```
① 配置层：EACAppConfig / EACAppExtraConfig / EACRefreshConfig / EACRotationConfig /
           EACDeviceConfig / EACAutoFreezeConfig / EACAutoStartConfig
           → applyAppConfigToService / applyRefreshConfigToAll / setAppScopeRefreshMode
② 绘制层：OnyxEACCanvasImpl（★ 官方自定义绘制钩子）
           beforeDrawText / beforeDrawBitmap / beforeDrawShape
           afterDrawText  / afterDrawBitmap  / afterDrawShape
           handleBeforeDrawBitmap / handleIconEAC / handleDrawVectorDrawable
           calculateTypeFromDSTAndBitmap   ← 按目标类型选刷新策略
           useImageGammaEAC / useImageTintEAC / simplifyPaint
           isInA2OrDURefreshMode
③ 事件层：PipeMessage（FIFO 协议，34 方法 / 62 字段）
           MSG_EPDC_UPDATE              ← EPD 更新
           MSG_NATIVE_SURFACE_UPDATE    ← 原生 Surface 更新
           MSG_INPUT_EVENT              ← 触摸/按键
           MSG_ACTIVITY_STATE_CHANGED / MSG_EAC_SCREEN_NOTE_STATE_UPDATE
           载荷：pkgName / clsName / pid / drawCount（帧序号）/
                 eventType / eventAction / keyCode / activityState / updateMode / viewType
```

## 二、入口与通信

```
入口：EInkHelper（★ 157 个公开方法，系统 framework.jar 内，任何 App 可调）
Binder 服务：OECService / IOECService（★ 66 个方法）
EPD 通道：/dev/onyx/epdc-listener（FIFO 命名管道）
  → libonyx_epd_listener.so（用户态）→ open(O_RDWR) + poll() + read()
  → 内核 EPD 驱动 → 波形 → 面板
```

## 三、IOECService 完整能力（66 方法）

### 色彩/显示
```
setColorMode / setBwMode / setColorConfig / setColorParameter
setCFAColorBrightness / setCFAColorSaturation     ← CFA 彩屏参数
setGlobalContrast / setMonoLevel / setEnhance / applyEnhanceStrategy
setDitherThreshold / setGcInterval / setIsGCAfterScrolling
```

### 刷新与性能
```
setAppScopeRefreshMode              ← App 级刷新模式（★ 双机/多 App 定制）
setDeviceDefaultScrollingRefreshMode
setAnimationDuration / setAntiFlicker / setTurbo / setUserMode
setAccessibilityTouchEventDelay
setEnable / isEnable
```

### 内存与管控
```
addCustomOOMAdjPackage / getCustomOOMAdjPackages    ← 自定义 OOM adj（保活）
addPreGrantPermissionPackage / getPreGrantPermissionPackages
getAutoFreezeApps / getDisallowedAutoFreezeApps
getDisallowedAutoStartApps / getDisallowedEACApps   ← ★ 哪些 App 被禁用 EAC
addAllowUseRegalModePackage / removeAllowUseRegalModePackage
setRoleHolderAsUser / setSystemCTPEnable / setDebug
```

### 查询
```
getColorConfig / getBwMode / getColorMode / getMonoLevel / getGlobalContrast
getEnhance / getAntiFlicker / getDitherThreshold / getGcInterval / getTurbo / getUserMode
getAnimationDuration / getAppScopeRefreshMode / getScrollingRefreshMode
getAppConfigBundle / getAppConfigFromService / getDeviceConfig / getDeviceExtraConfig
getAppExtraConfig / getRefreshConfig / getRotationConfig / getNoteConfig / getPaintConfig
getEACSystemConfig / getReadOnlyAppConfig / getReadOnlyDeviceExtraConfig
getFullPMAccessPkg / getSupportAdjustAutoStartApps / isAppConfigActive
isAppConfigSupportEAC / isPreGrantPermissionPackage / isCustomOOMAdjPackage
isSystemCTPEnable / getService / getContext
```

## 四、★ 对"Poke7 当算力 + 彩屏当 16:9 显示端"的映射

| 需求 | 官方机制 | 说明 |
|---|---|---|
| **拿彩色帧数据** | `OnyxEACCanvasImpl.beforeDrawBitmap(Bitmap)` | ★ 直接拿 Bitmap（彩色），零编码发给彩屏 |
| **帧同步** | `PipeMessage.MSG_NATIVE_SURFACE_UPDATE` + `drawCount` | 精确帧序号，双端对齐 |
| **触摸注入 Poke7** | `PipeMessage.MSG_INPUT_EVENT` + `setAccessibilityTouchEventDelay` | 彩屏触摸 → Poke7 官方通路 |
| **Poke7 当算力不烧墨水屏** | `setAppScopeRefreshMode` / EAC App 配置 | 让内容渲染到虚拟显示，墨水屏不参与 |
| **保持墨水屏正常** | `applyAppConfigToService`（按 App 隔离） | 阅读 App 不受影响 |
| **彩屏端显示** | 彩屏自己写 fbdev/DRM（标准 AOSP） | Poke7 侧只发原始帧 |

## 五、配套资产（Poke6 提取）
```
/root/fw/poke6_disp/
  framework.jar        ← 含 android.onyx.optimization 全部类（33MB）
  sys_epd/
    libonyx_epd_listener.so  29320B   ← EPD 用户态库（FIFO 读写）
    libonyx_neo_dither.so    19936B
    libonyx_babylon.so     1233600B   ← 渲染核心
  TouchMisc.sh         ← Wacom/EMTP 触控校准
  kernel / ramdisk.gz  ← Poke6 内核（stripped）
```
波形库：`/root/fw/epd_dump/eink_waveform.wbf` (484941B)

## 六、仍需真机验证
- [ ] beforeDrawBitmap 拿到的 Bitmap 是否为最终面板数据（含 dither 后？）
- [ ] PipeMessage 的 FIFO 二进制格式（header 结构）
- [ ] MSG_INPUT_EVENT 的注入通路是否双向
- [ ] Poke7 与 Poke6 的 EAC API 差异（Poke7 是新 so 代际）
