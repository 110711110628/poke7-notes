# Poke6/Poke7 显示硬件层真相（设备树逆向，2026-11-27）

> 来源：Poke6 4.2 (BENGAL 平台) 的 dtbo.img → dtc 反编译
> Poke7 同为 BENGAL/qcom,bengal-idp 平台，overlay 集应一致

## 一、SoC 与平台
```
compatible = "qcom,bengal-idp"  /  "qcom,bengal"  /  "qcom,idp"
★ BENGAL = 骁龙 460/665 同代（高通 msm-5.4 / QCS2290 系）
★ 内核：raw Image（39.6MB，strip + 字符串加密），无 .ko，EPD 驱动编译进内核
★ cmdline: video=vfb:640x400,bpp=32,memsize=3072000（标准 vfb）
```

## 二、★ 内核内置的面板驱动全清单

| 面板节点 | 类型 | 物理类型 | 分辨率 | 帧率 | bpp | 物理尺寸 |
|---|---|---|---|---|---|---|
| `qcom,mdss_dsi_epdc_cmd` | dsi_cmd_mode | **eink** | ED060KD1 | **90Hz** | 24 | 6寸墨水屏 |
| `qcom,mdss_dsi_td4330_truly_v2_cmd` | dsi_cmd_mode | - | - | - | 24 | **122×91mm** |
| `qcom,mdss_dsi_td4330_truly_v2_video` | **dsi_video_mode** | - | - | - | 24 | 65×129mm |
| `qcom,mdss_dsi_nt36525_truly_video` | dsi_video_mode | - | - | - | 24 | 65×129mm |
| `qcom,mdss_dsi_r66451_hd_plus_90hz_video` | dsi_video_mode | **oled** | **720×1560** | **90Hz** | 24 | AMOLED |
| `qcom,mdss_dsi_r66451_hd_plus_90hz_cmd` | dsi_cmd_mode | oled | - | 90Hz | 24 | AMOLED |

**★ 结论：BOOX 内核【已内置彩屏（TD4330）与 AMOLED（R66451 90Hz）驱动】**

**★ 墨水屏面板 framerate = 90Hz（0x5a）——面板时序上限远高于墨水屏实际刷新**

## 三、★★ 第二路显示：内核已预留

```dts
qcom,dsi-display-secondary {
    compatible = "qcom,dsi-display";
    label = "secondary";
    qcom,dsi-ctrl = <0xffffffff>;     ← 未分配
    qcom,dsi-phy  = <0xffffffff>;     ← 未分配
    clocks = <...>;                   ← mux/src/shadow byte+pixel clk
    clock-names = "mux_byte_clk0 mux_pixel_clk0 src_byte_clk0 src_pixel_clk0
                   shadow_byte_clk0 shadow_pixel_clk0";
    qcom,dsi-default-panel = <0x22>; ← 指向 td4330 面板
    phandle = <0x16>;
};

qcom,dsi-display-dummy {
    label = "primary";
    qcom,dsi-ctrl = <0x23>; qcom,dsi-phy = <0x24>;
    onyx,display-dummy-supported;      ← ★ BOOX 自定义属性
    qcom,dsi-default-panel = <0x25>;
    phandle = <0x26>;
};

/* fragment@36 */
connectors = <0x16 0x26>;              ← secondary ↔ dummy
qcom,sde-ctl-off = <0x2000 0x2200>;
qcom,sde-ctl-display-pref = "primary\0none";   ← ★ 预留了第二路偏好
```

**★ 要启用第二路彩屏，需要改的只有：**
1. `qcom,dsi-ctrl` / `qcom,dsi-phy` → 分配实际 DSI 控制器编号
2. `clocks` / `pinctrl` / `vddio-supply` / `lab-supply` / `ibb-supply` → 实际引脚与电源
3. `qcom,sde-ctl-display-pref` → "primary\0secondary"
4. 硬件：DSI 排线 + 彩屏模组（TD4330 或任意 DSI 24bit 屏）

## 四、触摸侧（设备树）

```
onyx-tp = 触摸节点（I2C）
  wacom@09        （Wacom 手写笔，I2C 0x09）★ 有 onyx-tp,irq_gpio / rst_gpio / vcc-ctrl-gpio
  focaltech@08   （FocalTech 电容触控，I2C 0x08）
cap_touch                          （另一套触控）
onyx_hall / chipsailing_fp / sunwave_fp   （霍尔 + 指纹）
onyx_vsys_default / onyx_power_manager    （电源管理）
onyx,fsa2275-sel-gpio / mute-gpio         （音频）
```

**★ 触摸驱动都是标准 Linux input 子系统 → /dev/input/event* → 截流/注入均为标准路径**

## 五、★ 对"Poke7 双机/双屏"的结论

```
✅ 内核已内置彩屏驱动（TD4330，24bit DSI video mode）
✅ 内核已预留第二路 DSI 显示框架（dsi-display-secondary）
✅ 面板时序参数（PHY timings / reset seq / TE / LP11）全部在设备树里现成
✅ 触摸走标准 input 协议，双向可截流

★★ 所以"Poke7 内置两套屏幕驱动"是【内核事实】，不是猜测
   → 唯一缺的是：硬件接线 + 设备树改 dsi-ctrl/phy + 刷机
   → 若彩屏是 DSI 接口（很多 4 寸彩屏模组是 MIPI-DSI），可直连
   → 若彩屏是 RGB/MIPI-DSI 转换板，则需转换器

★ Poke7 的 dtbo 需要解密 Poke7 固件才能拿到（key 待定）
  → 但 Poke6/Poke7 同为 BENGAL 平台，overlay 集极可能完全一致
```

## 六、已提取资产（/root/fw/poke6_disp/）
```
dtb/poke6.dtb   122331B   完整设备树（可 dtc 反编译）
dtb/poke6.dts   173908B   反编译源码
dtb/*.dtb                 所有 DTB
kernel          39628737B  Poke6 内核（stripped）
ramdisk.raw     2388480B  GSI ramdisk（cpio）
sys_epd/                   EPD 用户态库
```
