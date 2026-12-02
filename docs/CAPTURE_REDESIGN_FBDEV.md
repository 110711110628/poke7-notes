# bl_capture 重构：kprobe → fbdev（v4）

> 目标设备：BOOX Poke7 / 4.19.157-perf-g1ce30cdbf96e-dirty
> 依据：设备实测内核配置 + 从裸 Image 还原的 114,661 符号表（`vmlinux.elf`）
> 状态：**设计已定稿、代码已写；编译验证未做**（缺 4.19 内核头文件，见第 7 节）

---

## 1. 一句话结论

旧版 `bl_capture.ko` 基于 **kprobe 挂 DRM plane**，在这台设备上有**三重不可行**；
新版改为 **fbdev notifier + `fb_ops` 包装**，全部依赖都是内核已导出的官方接口，且**顺带砍掉了整个 dma_buf 依赖链**。

---

## 2. 证据链（全部来自设备本身，非推测）

| # | 事实 | 来源 | 影响 |
|---|---|---|---|
| ① | `# CONFIG_KPROBES is not set` | `/proc/config.gz`（设备直读） | kprobe 方案**在内核配置层被关闭** |
| ② | `register_kprobe` 无 `__ksymtab` 条目；全内核 `kprobe` 相关导出数 = 0 | `vmlinux.elf` nm | 不是"没导出"，是**功能没编进来** |
| ③ | `CONFIG_FB_ONYX_SOFTWARE_EPDC=y`、`CONFIG_FB_MSM_MDSS_EPDC_PANEL_PERF=y`、`CONFIG_FB_ONYX_SOFTWARE_EPDC_SDM662_PERF=y` | config | ONYX 墨水屏走 **fbdev**，不是 DRM atomic |
| ④ | `fb_register_client` / `fb_unregister_client` / `fb_notifier_call_chain` / `register_framebuffer` / `fb_set_var` / `fb_pan_display` / `fb_blank` 全部有 `__ksymtab_` | `vmlinux.elf` | 官方钩子齐全，**无需任何地址 hack** |
| ⑤ | `dma_buf_get()` 的第一个参数是 **fd**，旧代码却传了 GEM handle | 源码审阅 | 旧版即便 kprobe 可用也取不到帧（隐藏 bug） |
| ⑥ | `bl_net` 用 `dma_buf_vmap` 拿虚拟地址后 `sock_sendmsg`，**不是零拷贝** | `bl_net.c:85/112/146` | dma_buf 对发送端毫无收益，可以整条砍掉 |
| ⑦ | `CONFIG_ONYX_EINK_ES133TT3_2200x1650=y` | config | 真实面板 **2200×1650**，不是之前假设的 1448×1072 |
| ⑧ | `CONFIG_ONYX_EPDC_DISPLAY_BUF_PIXEL_FORMAT_RGBA=y` | config | 缓冲是 **RGBA（bpp=4）** |
| ⑨ | `uinput_register_device` **在内核里根本不存在**（uinput 只提供 `/dev/uinput`） | `vmlinux.elf` | 影响 `bl_input`，见附录 |

---

## 3. 旧设计的三重问题

```
旧：kprobe(drm_atomic_helper_update_plane) → plane->fb → fb->buf → bo->handle → dma_buf_get(handle)
     ↑ ① 内核没编 kprobes          ↑ ② 这条链是 DRM，而本机墨水屏是 fbdev
                                                      ↑ ③ dma_buf_get 要 fd，给的是 handle
```

三处独立致命，任一处都导致"一句代码都取不到帧"。

---

## 4. 新架构

```
        ┌────────────── bl_capture.ko（重写） ──────────────┐
        │  fb_register_client()                             │
        │      ↓ FB_EVENT_FB_REGISTERED → fb_info *         │
        │  info->fbops = &g_shadow_ops（副本，包 4 个函数）  │
        │      ↓ 驱动每次刷新                                │
        │  bl_pan_display / bl_imageblit / bl_copyarea /     │
        │  bl_fillrect  → 先调原函数，再取帧                 │
        │      ↓                                            │
        │  校验 (2200×1650 / bpp 4/2 / stride / 上限)        │
        │      ↓                                            │
        │  bl_core_submit_frame(&src)   ← 纯指针，无 dma_buf │
        └───────────────────────────────────────────────────┘
                        ↓  core 内 ping-pong 双缓冲拷贝
        ┌────────────── bl_core.ko（小改） ─────────────────┐
        │  submit: memcpy 到空闲槽（队列深度仍为 1）         │
        │  take  : 借出槽 → bl_net                          │
        │  put   : 归还槽                                   │
        └───────────────────────────────────────────────────┘
                        ↓
        ┌────────────── bl_net.ko（3 行改动） ──────────────┐
        │  删掉 dma_buf_vmap/unmap，直接用 f->data          │
        │  发完调用 bl_core_put_frame(f) 归还              │
        └───────────────────────────────────────────────────┘
```

**为什么用 `fb_ops` 包装而不是只靠 notifier**：
fb notifier 只会在 **注册/注销/blank/mode change** 时触发，**每次画面刷新不会触发**。
所以必须包装 `fb_ops` 里真正被调用的那四个函数，才能拿到"这一刻有帧"的时机。

**为什么这样做是安全的**：
- 只改 `info->fbops` 这个**指针字段**（`struct fb_info` 本身可写），不碰驱动里 `static const struct fb_ops`
- 不需要 `set_memory_rw`（本机 `CONFIG_STRICT_KERNEL_RWX=y`，改只读段会触发保护）
- 不需要 `kallsyms_lookup_name`（本机它**未导出**，实测 `__ksymtab` 无条目）
- 包装函数先调原实现，语义不变；卸载时按 `fbops == &g_shadow_ops` 判断后还原
- 取帧前做尺寸/格式/上限校验，不合规只累加 `bad` 计数，**绝不读野指针**

---

## 5. 精确改动（三处）

### 5.1 `bl_proto.h` — 追加一个结构

```c
/* ---- 帧源描述（截流 → 核心）----
 * 纯指针传递，不再经过 dma_buf。
 * 生命周期：调用 bl_core_submit_frame() 期间有效即可（core 会立即拷贝）。
 */
struct bl_frame_src {
	const void *vaddr;      /* 线性内核虚拟地址 */
	__u32 bytes;            /* 有效字节数 = stride * height */
	__u16 width;
	__u16 height;
	__u16 stride;           /* 行字节数 */
	__u8  bpp;              /* 2 或 4 */
	__u8  format;           /* BL_FMT_* */
	__u16 chroma_stride;    /* NV12 用，RGB 系填 0 */
};
```

### 5.2 `bl_core.c` — 换掉整个 dma_buf 路径

```diff
 struct bl_frame {
 	struct list_head list;
-	struct dma_buf *dbuf;
-	__u32 offset;
+	void *data;            /* 指向 core 内部 ping-pong 槽 */
+	int slot;              /* 0..1 */
+	__u32 bytes;
 	__u32 w, h, pitch, bpp, format, chroma_stride;
 };
```

```c
/* ping-pong 双缓冲：depth-1 队列 + 发送中不覆盖 */
static void *g_slot_buf[2];
static size_t g_slot_size;            /* 由首次 submit 决定，之后只增不减 */
static int g_slot_busy[2];

static int bl_core_grow_slots(size_t need)
{
	int i;
	void *nb;

	if (need <= g_slot_size)
		return 0;
	for (i = 0; i < 2; i++) {
		nb = kvzalloc(need, GFP_KERNEL);
		if (!nb)
			return -ENOMEM;
		kvfree(g_slot_buf[i]);
		g_slot_buf[i] = nb;
	}
	g_slot_size = need;
	return 0;
}

static int bl_core_free_slot(void)
{
	int i;

	for (i = 0; i < 2; i++)
		if (!g_slot_busy[i])
			return i;
	return -1;
}

int bl_core_submit_frame(const struct bl_frame_src *src)
{
	struct bl_frame *f;
	unsigned long flags;
	int slot;

	if (!src || !src->vaddr || !src->bytes)
		return -EINVAL;
	if (src->bpp != 2 && src->bpp != 4)
		return -EINVAL;
	if (bl_core_grow_slots(src->bytes))
		return -ENOMEM;

	f = kzalloc(sizeof(*f), GFP_KERNEL);
	if (!f)
		return -ENOMEM;

	spin_lock_irqsave(&g_lock, flags);
	/* 丢弃旧帧（交互场景延迟优先），并把它的槽释放 */
	while (!list_empty(&g_queue)) {
		struct bl_frame *old = list_first_entry(&g_queue, struct bl_frame, list);
		list_del(&old->list);
		g_slot_busy[old->slot] = 0;
		g_queued--;
		g_stats.dropped++;
		kfree(old);
	}
	slot = bl_core_free_slot();
	if (slot < 0) {                       /* 两个槽都在发送中：丢帧 */
		spin_unlock_irqrestore(&g_lock, flags);
		kfree(f);
		return -EAGAIN;
	}
	g_slot_busy[slot] = 1;
	spin_unlock_irqrestore(&g_lock, flags);

	memcpy(g_slot_buf[slot], src->vaddr, src->bytes);

	f->data = g_slot_buf[slot];
	f->slot = slot;
	f->bytes = src->bytes;
	f->w = src->width;  f->h = src->height;
	f->pitch = src->stride;  f->bpp = src->bpp;
	f->format = src->format; f->chroma_stride = src->chroma_stride;

	spin_lock_irqsave(&g_lock, flags);
	list_add_tail(&f->list, &g_queue);
	g_queued++;
	g_stats.frames_in++;
	spin_unlock_irqrestore(&g_lock, flags);

	atomic_inc(&g_frame_id);
	wake_up(&g_wq);
	return 0;
}
EXPORT_SYMBOL_GPL(bl_core_submit_frame);

/* bl_net 发完必须归还槽 */
void bl_core_put_frame(struct bl_frame *f)
{
	unsigned long flags;

	if (!f)
		return;
	spin_lock_irqsave(&g_lock, flags);
	if (f->slot >= 0 && f->slot < 2)
		g_slot_busy[f->slot] = 0;
	spin_unlock_irqrestore(&g_lock, flags);
	kfree(f);
}
EXPORT_SYMBOL_GPL(bl_core_put_frame);
```

> `bl_core_take_frame()` 逻辑不变，只是不再需要 `dma_buf_get`。

### 5.3 `bl_net.c` — 三行改动

```diff
-	va = dma_buf_vmap(f->dbuf);
+	va = (void *)f->data;
 	if (!va) { ... }
 	...
-	dma_buf_unmap(f->dbuf, va);
-
 	...
-			dma_buf_put(f->dbuf);
+			bl_core_put_frame(f);
```

同时把文件顶部 extern 改成新签名：

```diff
-extern int bl_core_submit_frame(struct dma_buf *, __u32, __u32, __u32, __u32, __u32, __u32, __u32);
+extern int bl_core_submit_frame(const struct bl_frame_src *);
+extern void bl_core_put_frame(struct bl_frame *);
```

---

## 6. 新版 bl_capture 的关键行为

| 行为 | 实现 |
|---|---|
| 拿到 fb_info | `fb_register_client()`；若内核已注册（我们的模块晚于 fb 加载），直接读 `registered_fb[0]`（该符号**已导出**） |
| 捕获时机 | 包装 `fb_pan_display` / `fb_imageblit` / `fb_copyarea` / `fb_fillrect`，先调原函数再取帧 |
| 暂停感知 | `FB_EVENT_BLANK` 置 `g_blank`，blank 期间不取帧（省电，也避免读到未初始化缓冲） |
| 恢复补帧 | unblank 时主动补一帧，避免彩屏残留旧画面 |
| 尺寸校验 | 默认 2200×1650（来自 config），可用 `expect_w`/`expect_h` 参数覆盖；0 = 不校验 |
| 失败姿势 | 全部走"只计数不动作"，`/dev/blcapture` 的 `BL_IOC_STATUS` 可读 `bad`/`submit_err` 定位 |
| 手动校准 | 新增 `BL_IOC_GRAB_NOW`，真机上可强制取一帧验证链路 |

---

## 7. 验证状态（诚实标注）

| 项 | 状态 |
|---|---|
| kprobe 不可用 | ✅ 已实证（config + 符号表） |
| ONYX 走 fbdev | ✅ 已实证（config） |
| 所需符号全部已导出 | ✅ 已实证（逐个查 `__ksymtab_`） |
| 面板 2200×1650 / RGBA | ✅ 来自 config 宏名 |
| 新版 `bl_capture.c` 逻辑 | 🟡 已写完、已自审；**未编译** |
| `bl_core.c` / `bl_net.c` 改动 | 🟡 已给出精确 diff；**未编译** |
| 真机 insmod | ❌ 未做（需 root） |
| `fb_ops` 里 ONYX 实际实现了哪几个 | ❓ **未确定** —— 驱动是 local 符号，符号表里查不到 `onyx_*fb_ops`。新版已做成"有哪个包哪个"，不依赖具体实现 |

**为什么未编译**：需要 4.19.157 对应的内核头文件树。厂商从未发布源码（见 `kernel-source-hunt` 结论），只能用 CAF msm-4.19 或第三方 bengal 树做近似编译；`CONFIG_MODVERSIONS=y` 要求符号 CRC 与实际内核一致，所以还要先重建 `Module.symvers`（`__kcrctab` 段边界完整，方法已确定）。

---

## 8. 风险与回滚

- **设计层面已无高危点**：不写只读段、不猜函数地址、不改页表、不碰 dma_buf 生命周期
- **最大未知**：ONYX 的 `fb_ops` 是否真的走 `fb_pan_display`（有些 EPDC 驱动用自定义 ioctl 直接刷屏，绕过 fb_ops）
  - 应对：模块加载后用 `BL_IOC_STATUS` 看 `captured` 是否增长；若恒为 0，说明刷新不走 fb_ops，需改挂 `fb_ioctl` 或改用 sysfs 通知
- **回滚**：`rmmod bl_capture` 即还原 `info->fbops`；模块本身不持久化任何状态

---

## 附录：顺带发现的两个影响其它模块的事实

1. **`uinput_register_device` 在本内核中不存在**（`CONFIG_INPUT_UINPUT=y` 但只提供 `/dev/uinput` misc 设备）。
   → `bl_input.ko` 若打算"内核里注册 uinput 设备"，走不通。改为：
   - 方案 A：内核侧用已导出的 `input_register_device` + `input_event` 自建虚拟输入设备
   - 方案 B：用户态直接写 `/dev/uinput`（**推荐**，`bl_input` 用户模块本来就在用户态）
2. **`register_chrdev` / `class_create` 的实际导出名是 `__register_chrdev` / `__class_create`**（双下划线）。
   直接写 `register_chrdev` / `class_create` 会**链接失败**；或改用 `register_chrdev_region` / `misc_register`（均已导出）。
