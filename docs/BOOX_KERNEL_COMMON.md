# BOOX 内核通用性验证 + EPD 内核接口规格（2026-11-27）

## 一、★ 内核通用性结论（回答"不同型号内核是否通用"）

### 三型号实测对比
| 机型 | 内核大小 | 符号/字符串 | 平台 |
|---|---|---|---|
| **Poke6** (4.2) | 39,628,737 B | ★ **全加密**（仅 194 段乱码，无任何可读符号） | qcom,bengal-idp |
| **NoteX3Plus** (2026) | 40,799,424 B | ★ **全加密**（同 Poke6） | 同 |
| **P6ProC** (4.2.3, 2026-09) | 60,735,504 B | ★ **完整可读**（epdc×187, onyx×1175, mdss×288, dsi_×188, panel×316） | 同 |

**cmdline 三机型一致**：
```
video=vfb:640x400,bpp=32,memsize=3072000  service_locator.enable=1
swiotlb=2048  lpm_levels.sleep_disabled=1  msm_rtb.filter=0x237
```
（ramdisk 大小也几乎相同：1,149,638 / 1,149,638 / 1,149,609 → **同一套 ramdisk 模板**）

### 结论
```
✅ 内核【代码通用】：三型号同一套 onyx_epdc / ebc 驱动、同一设备树 overlay 集、同一 cmdline
✅ 加固是【编译期选项】：Poke6/Poke7 开启字符串加密 + 符号 strip；P6ProC 未开启
★ 推论：P6ProC 内核的符号表 = Poke7 内核的符号字典
   → 在 Poke7 加固内核上可用【模式匹配】定位同名函数（epdc_* / onyx_epdc_*）
★ 推论2：同一平台(BENGAL) → Poke7 的 dtbo 应含 Poke6 同样的面板 overlay 集
         （td4330 彩屏 / r66451 AMOLED / epdc 墨水屏 + dsi-display-secondary）
```

## 二、★ EPD 内核接口完整规格（来自 P6ProC 内核符号与字符串）

### 驱动结构
```
onyx_epdc        BOOX 自研 EPD 控制器驱动（挂 MDP/SDE）
ebc_open/ebc_ioctl/ebc_mmap    EBC(EPD Buffer Control) 设备节点 /dev/onyx_epdc
epdc_msg_task / epdc_msg_thread          帧消息队列
epdc_refresh_waveform_task(_pre/_thread) 波形刷新任务
epdc_active_luts / epdc_colliding_luts   波形 LUT 管理（含冲突检测）
drm_epdc_update / drm_atomic_helper_update_plane_epdc   ★ 接入 DRM atomic
__msm_atomic_commit_epdc / __sde_crtc_atomic_flush_epdc / __sde_plane_atomic_update_epdc
__sde_plane_prepare_fb_epdc / __complete_commit_epdc
```

### 版本标识
```
ONYX_EBC_DRIVER_VERSION_2.00
ONYX_TCON_DRIVER_VERSION_1.00
"ONYXEPDC_FB: $Revision: 2.0 $"
```

### ioctl 命令全集（★ 用户态可拦截 ★）
```
GET_EBC_BUFFER                 取帧缓冲
GET_EBC_BUFFER_INFO            取缓冲信息
GET_EBC_DRIVER_SN              取驱动序列号
SET_EBC_SEND_BUFFER            ★ 发送缓冲区（帧数据出口）
SET_EBC_SEND_UPDATE            ★ 发送更新（带 x,y,w,h 矩形 + flags）
SET_EBC_CLEAR_ALL_UPDATE       清除所有更新
SET_EBC_WAIT_ALL_UPDATE_COMPLETE
SET_EBC_FORCE_WAVEFORM         强制指定波形
SET_EBC_LUT_ENABLE             ★ 启用/禁用 LUT
SET_EBC_UPDATE_SCHEME          更新方案
SET_EBC_EXTBUF_SYNC_FB_ENABLE  外部缓冲与 FB 同步
SET_EBC_GAMMA_TAB              Gamma 表
SET_EBC_UPD_LIST_SIZE          更新列表大小
GET_EBC_CAPTURE_ALL_BUFFER / GET_EBC_CAPTURE_ALL_NAME
SET_EBC_CAPTURE_ALL_START / SET_EBC_CAPTURE_SRART(typo) / SET_EBC_CAPTURE_STOP
```

### 帧更新格式（★ 局部刷新协议 ★）
```
"%s(): SET_EBC_SEND_UPDATE -- magic[%d] [x=%d y=%d w=%d h=%d]!flags = 0x%x!"
"%s(): SET_EBC_SEND_UPDATE -- update_marker[%d] flags[0x%x]"
"%s(): SET_EBC_SEND_UPDATE cost [%ld.%ld ms] tt1[%ld us] tt2[%ld us] point tt3[%ld us]. magic[%d]."
→ 结构: magic | x | y | w | h | flags
→ ★ 这就是"墨水屏局部刷新"的协议：只刷矩形区域
```

### 手写加速（★ 与刷率直接相关 ★）
```
EPDC_FLAG_HANDWRITE
"%s(): EPDC_FLAG_HANDWRITE! handwrite_pause[1], so resume UPDATE_SCHEME_HANDWRITE!"
"%s(): HANDWRITE mode!! pen down! -- skip ######## not handwrite magic[%d]!"
"%s(): handwrite memory allocated ok! virt_buf_handwrite = 0x%p, phy_buf_handwrite = 0x%lx!"
"%s(): [virt_buf_handwrite] [system ion] vma start: 0x%lx, buffer pfn: 0x%lx, size: 0x%lx"
"%s(): setting upd scheme level to %d. drm_change[%d] handwrite_pause[%d] force[%d]"
"%s(): ebc_set_timing_buf err! panel_width %d not support!"
→ ★ 手写笔落下时走独立 ion 缓冲 + 独立波形 → 笔迹延迟低
→ ★ 墨水屏手写加速 = 局部刷新的极致（只刷笔迹区域）
```

### 波形（LUT）管理
```
waveform_list / waveform_free_list / waveform_release_list
"pnum=%d fmt=0x%x mode=%d luts[0x%x, 0x%x 0x%llx]"  ← panic_lut, robust_lut, danger_lut
"pnum=%d fmt=%d lut=0x%x lin:%d"
"%s(): force use auto waveform mode, because reagl disabled!"
ebc_set_timing_buf_16bits_v1 / _v2 / _lvds
ebc_check_timing_buf_16bits
qdss-presets / reg-presets（高通 EPDC 预设）
```

### 用户态属性（DRM property 通道）
```
EPDC_UPDATE_PARMS_ADDR    ★ 更新参数结构体的用户态地址
EPDC_UPDATE_CNT           ★ 更新块数量
ONYX_NODE_RESERVED / ONYX_NODE_USI_BATT / ONYX_NODE_USI_ENABLE
ONYX_NODE_USI_HAPTIC_STRENGTH / ONYX_NODE_USI_HAPTIC_TYPE
```

### 触摸驱动
```
onyx_tp (BOOX 触摸) / onyx_fts
onyx_tp_debug.onyx_tp_debug_level
ONYX_TP_NODE_MAX / ONYX_TP_NODE_UNKNOW
```

## 三、★ 对"Poke7 截流方案"的直接影响

```
最优内核截流点（三选一，均已定位到函数名）：
 ① drm_atomic_helper_update_plane_epdc   ← 彩色 framebuffer 提交（EPDC 转换前）★ 拿彩色
 ② __sde_plane_prepare_fb_epdc / __complete_commit_epdc  ← 同层备选
 ③ ebc_ioctl 的 SET_EBC_SEND_UPDATE        ← 用户态可拦截（不需内核模块！）★ 最易上手

★ 关键：Poke7 加固内核无符号 → 用【模式匹配】（对比 P6ProC 内核的函数字节特征）
  或直接用 ③（用户态 ioctl 拦截，无需定位内核地址）

★ 触摸反向通道：onyx_tp 驱动（标准 input 子系统）
```

## 四、已提取资产
```
/root/fw/kern_cmp/
  Poke6_kernel        39628737B   加固内核（无符号）
  NoteX3Plus_kernel   40799424B   加固内核
  P6ProC_kernel       60735504B   ★ 可读内核（符号字典）
  *_dt / *_ramdisk                 设备树与 ramdisk
```
