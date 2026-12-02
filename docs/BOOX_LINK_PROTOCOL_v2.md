# BOOX 双机直连传输协议 v0.2（面向 2018 内核彩屏，2026-11-27）

> v0.1 → v0.2 变更：
>   ① 格式优先级改为 H.264 优先（2018 内核兼容性最高）
>   ② 增加无 dma_buf helper 的降级路径
>   ③ 彩屏端固定为用户态接收（不追求零拷贝）
>   ④ 增加 G12 作为彩屏替身的联调方案

## 一、角色与硬约束

```
主机 Poke7：骁龙(BENGAL)，GPU 有硬件编解码，root
彩屏    ：Android 8 + 2018 内核，4核/1.5G，root 或半 root，
          640×1136 竖屏 LCD，★ 必须用硬件解码（CPU 扛不住裸帧 memcpy）
★ 比例一致（都是 9:16 竖屏 640×1136），无需旋转/缩放
```

## 二、格式优先级（自动降级）

```
协商顺序（主机按彩屏能力选择）：
 1) H.264 码流   ★ 首选：任何 2018 设备必有硬解；带宽 2-5Mbps
 2) NV12 裸帧    次选：GPU 原生输出，零编码；带宽 = W*H*1.5
 3) RV16 裸帧    兜底：老 GPU/老内核兼容；带宽 = W*H*2
降级触发：接收端上报 STATS{drop, rtt, bw_ok:false} 或 ACK 超时
```

## 三、帧数据协议（UDP，主机 → 彩屏）

### 头部（32 字节，网络序）
```
0x00  4  magic        0x42584C4B ('BXLK')
0x04  2  version      0x0002
0x06  2  flags        bit0=关键帧(仅H.264) bit1=色彩空间变更 bit2=触摸携带
0x08  4  frame_id     递增（检测丢帧）
0x0C  4  timestamp_us 主机单调时钟 μs（时钟同步）
0x10  2  width
0x12  2  height
0x14  1  format       0=H264 1=NV12 2=RV16 3=RGBA8888
0x15  1  bpp
0x16  2  stride
0x18  2  chroma_h_stride  (NV12 用)
0x1A  2  reserved
0x1C  4  payload_len
0x20  4  crc32        (头部+负载，可选)
```

### 负载
```
H264：Annex-B 起始码分片（每包 ≤ 1200B，或 MTU 1400）
NV12：Y 平面(stride*height) + UV 平面(chroma_h_stride*height/2)
RV16：行优先
```

### 丢帧/背压
```
主机：发送队列深度 1；未收到 ACK 或超时 100ms → 丢弃新帧
彩屏：frame_id 不连续 → 丢弃旧帧，只显示最新
★ 交互场景：延迟优先于完整性
```

### 速率自适应
```
测 RTT（控制面时间戳）与实际吞吐
需求 = payload_len * fps
若 需求 > 0.75 * 实测吞吐：
   H264 → 降 fps(30→20→15) → 降码率(4M→2.5M→1.5M)
   裸帧 → 降 fps → 降分辨率(渲染层缩放) → 换 H264
```

## 四、控制面（TCP:5002，JSON 行）

```
主机 → 彩屏
  HELLO   {"proto":2,"caps":["H264","NV12","RV16"],"maxFps":30}
  CONFIG  {"w":640,"h":1136,"fps":30,"format":"H264","bitrate":3000000,"gop":15}
  FRAME_ACK{"id":123,"t":...}
  TOUCH   {"dir":"down","x":100,"y":200,"action":0}      触摸（反向通道）
  MODE    {"display":"local|both|external"}              本机墨水屏显示模式

彩屏 → 主机
  HELLO_ACK {"proto":2,"cap":{"fmt":["H264"],"w":640,"h":1136,"fps":60},
             "hwdec":["c2.android.avc.decoder","OMX.MTK.VIDEO.DECODER.AVC"]}
  STATS   {"rx":100,"drop":3,"rtt_ms":8.2,"bw_mbps":18}
  TOUCH   {"dir":"up","x":320,"y":568,"action":0}
```

## 五、时钟同步
```
主机周期性 PING{t_host} → 彩屏立即 PONG{t_host, t_dev}
彩屏估 offset = t_host - t_dev - rtt/2
触摸事件转换到主机时间轴后回传
```

## 六、内核模块（Poke7 侧，可选优化）
```
/dev/booxlink
  ioctl: SET_CONFIG / SET_PEER / FRAME_READ / STATS
  mmap: 帧环形缓冲
  poll:  新帧 POLLIN
★ 老内核无 dma_buf helper → 退化为 copy_to_user + sendto（用户态等价）
★ 真正的内核态收益：省一次用户态拷贝 + 不受调度抖动影响
```

## 七、彩屏端实现（用户态，2018 内核友好）

```
方案 A（推荐，硬件解码零拷贝）
  接收 UDP → 写入 MediaCodec(c2.android.avc.decoder) 输入 buffer
          → 输出 buffer 直接给 SurfaceTexture/Display
  ★ CPU 只做 socket→codec 的 memcpy（已编码数据，2-5Mbps，微不足道）
  ★ Android 8 的 MediaCodec + MediaPlayer/RTSP 都能用
    → 甚至可以直接用系统播放器播 RTSP！

方案 B（无硬解时的兜底）
  接收 NV12 → memcpy 到 /dev/graphics/fb0（root 需要）
  ★ 会与 SurfaceFlinger 抢屏，需谨慎

★ 落地建议：先用系统播放器（VLC/MPV/系统视频）播 RTSP 验证链路，
  再写自定义接收器
```

## 八、★ G12 作为彩屏替身（不等真彩屏）
```
G12 实测已满足：
  ✓ /dev/graphics/fb0 root 可写（640×1136，stride 2560，bpp32）
  ✓ c2.mtk.avc.decoder / c2.android.avc.decoder 硬解
  ✓ OMX.MTK.VIDEO.ENCODER.AVC 硬件编码（★ 可当主机测试源）
  ✓ PowerVR GE8320，GLES 3.2
  ✓ nc / tcpdump / toybox，Termux 可装 ffmpeg / mpv
★ 用 G12 代替彩屏，可完整跑通：
   Poke7(取帧/编码) → UDP → G12(硬解显示) → 验证延迟/带宽/丢帧
★ 真彩屏到手后只换硬件，协议不变
```

## 九、里程碑
```
M0 ✅ 协议规格定稿（本文件）
M1 G12 当彩屏替身：用 mpv/ffmpeg 收 RTSP/H264 → 验证显示链路  ← 不需 Poke7
M2 Poke7 用户态取帧（大神码 beforeDrawBitmap）→ 发送 → G12 显示
M3 触摸反向通道（彩屏 → Poke7 uinput 注入）
M4 内核模块化（可选优化）
M5 若要物理副屏：改设备树启用 dsi-display-secondary + 硬件接线
```

## 十、已验证前提
```
彩屏端（G12 实测）：
  ✓ fb0 root 可写，640×1136@60Hz，stride 2560
  ✓ H.264/HEVC/VP9 硬解 + H.264 硬编
  ✓ GPU PowerVR GE8320 / GLES 3.2
  ✓ nc / tcpdump / toybox；Termux 可装 ffmpeg/mpv
主机端（Poke7 逆向结论）：
  ✓ 大神码 2.0 beforeDrawBitmap 彩色帧拦截点
  ✓ 内置 TD4330 彩屏 + AMOLED 90Hz 驱动，第二路 DSI 已预留
  ✓ EPD 走用户态 FIFO
网络：
  ✗ G12 与 Poke7 目前无通路（Poke7 开热点 / 公网中转 二选一）
```
