"""muyu-face core — 小米平板 7 Pro (muyu) 面容解锁的共用逻辑。

硬件/驱动事实（见 ubuntu/docs/STATUS.md 面容解锁一节）：
  * 前置 OV32D40 通过 media0 拓扑接到 /dev/video0，直接 v4l2 拉流会
    "Failed to start media pipeline: -32 (EPIPE)"，必须用 libcamera。
  * libcamera 0.2 没有软 ISP：输出 3264x1836 SBGGR10_CSI2P 原始 Bayer
    （5 字节 / 4 像素，stride 4080 = 3264*10/8），单帧 7490880 字节。
  * 这些 Python 绑定只装在 multiarch 的 site-packages 里，不在 sys.path。

处理链：
  原始 Bayer --(4x4 块均值, 不解马赛克)--> 459x816 灰度 --(百分位拉伸+CLAHE)
  --(4 个方向试 Haar)--> 人脸框 --(128x128 归一化块)--> LBPH 比对

Haar 只认正立人脸，所以 4 个方向各试一次即可自校准手持方向；实测一次全扫
约 0.15 秒，因此不需要额外记录朝向也能用，只是记住朝向可以省掉 3/4 的开销。
"""
import json
import mmap
import os
import select
import subprocess
import sys
import time

import numpy as np

try:
    import cv2
except Exception as exc:  # pragma: no cover
    sys.stderr.write("muyu-face: 无法加载 OpenCV: %s\n" % exc)
    raise

W, H = 3264, 1836                  # SBGGR10_CSI2P 有效像素
RAW_BYTES = W * H * 5 // 4         # 7490880
SUBDEV = "/dev/v4l-subdev28"       # ov32d40 的 v4l2 子设备
DATADIR = "/var/lib/muyu-face"
CONF = os.path.join(DATADIR, "config.json")
MODEL = os.path.join(DATADIR, "model.yml")
SAMPLE_DIR = os.path.join(DATADIR, "samples")
LOG = "/var/log/muyu-face.log"
CASCADE = "/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml"
FACE_SIZE = 128
MULTIARCH = "/usr/lib/aarch64-linux-gnu/python3.12/site-packages"

DEFAULTS = {
    "enabled": True,
    "gain": 15872,        # OV32D40 模拟增益上限（默认 7936 的预览明显偏暗）
    "exposure": 2500,     # 曝光（行），驱动暴露 4..2539
    "rotation": 0,        # np.rot90 的 k；enroll 时自动写入
    "threshold": 55.0,    # LBPH 距离，越小越像
    "min_face": 64,       # 最小人脸边长（459x816 灰度坐标系）
    "scale": 1.12,
    "neighbors": 5,
    "samples": 6,
    "avg": 3,             # 认证时平均几帧降噪
}


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def load_conf():
    cfg = dict(DEFAULTS)
    try:
        with open(CONF, encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    except Exception:
        pass
    return cfg


def save_conf(cfg):
    os.makedirs(DATADIR, exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cfg, fh, indent=2, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, CONF)


# ------------------------------------------------------------------ 原始帧

def unpack(data):
    """5 字节/4 像素的 MIPI 10bit packed → 10bit 原始拜耳图 (uint16)。"""
    n = W * H
    b = data[: n // 4 * 5].reshape(-1, 5).astype(np.uint16)
    p0 = b[:, 0] | ((b[:, 4] & 0x03) << 8)
    p1 = ((b[:, 0] >> 2) | ((b[:, 1] & 0x0F) << 6)) & 0x3FF
    p2 = ((b[:, 1] >> 4) | ((b[:, 2] & 0x3F) << 4)) & 0x3FF
    p3 = ((b[:, 2] >> 6) | (b[:, 3] << 2)) & 0x3FF
    raw = np.empty(n, dtype=np.uint16)
    raw[0::4] = p0
    raw[1::4] = p1
    raw[2::4] = p2
    raw[3::4] = p3
    return raw.reshape(H, W)


def to_gray(raw, k=4):
    """4x4 块均值降采样（不解马赛克）→ 459x816 灰度，百分位拉伸 + CLAHE。"""
    h, w = raw.shape
    hh, ww = h // k * k, w // k * k
    blocks = raw[:hh, :ww].astype(np.uint32).reshape(hh // k, k, ww // k, k)
    g = (blocks.sum(axis=(1, 3)) >> 6).astype(np.float32)      # 0..255
    lo, hi = np.percentile(g, [1.0, 99.0])
    if hi - lo < 8:
        hi = lo + 8
    g = np.clip((g - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)


def set_sensor(exposure, gain):
    """写子设备控件。失败不致命（libcamera 用自己的一套默认值）。"""
    try:
        subprocess.run(
            ["v4l2-ctl", "-d", SUBDEV, "-c", "exposure=%d" % exposure,
             "-c", "analogue_gain=%d" % gain],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        pass


# ------------------------------------------------------------------ 摄像头

class CameraError(RuntimeError):
    pass


class Camera:
    """libcamera 0.2 python 绑定的流式取帧封装。

    绑定里 CameraManager 只能取单例、streams 是 set、Request.buffers 是
    {Stream: FrameBuffer}、Plane 只有 fd/offset/length 没有 bytes_used，
    所以帧数据靠 mmap(fd) 读，自己数 RAW_BYTES。
    """

    def __init__(self, cfg=None):
        cfg = cfg or load_conf()
        if MULTIARCH not in sys.path:
            sys.path.insert(0, MULTIARCH)
        try:
            import libcamera as lc
        except Exception as exc:
            raise CameraError("libcamera python 绑定不可用: %s" % exc)
        self.lc = lc
        self.cm = lc.CameraManager.singleton()
        cam = self._pick(self.cm.cameras, lc)
        if cam is None:
            raise CameraError("找不到前置摄像头")
        self.cam = cam
        set_sensor(cfg["exposure"], cfg["gain"])
        try:
            cam.acquire()
            conf = cam.generate_configuration([lc.StreamRole.Viewfinder])
            cam.configure(conf)
            self.stream = list(cam.streams)[0]
            self.alloc = lc.FrameBufferAllocator(cam)
            self.alloc.allocate(self.stream)
            self.bufs = list(self.alloc.buffers(self.stream))
            self.page = mmap.PAGESIZE
            self.maps = {}
            for b in self.bufs:
                pl = b.planes[0]
                base = pl.offset - (pl.offset % self.page)
                self.maps[(pl.fd, pl.offset)] = mmap.mmap(
                    pl.fd, pl.length + (pl.offset - base), mmap.MAP_SHARED,
                    mmap.PROT_READ, offset=base)
            cam.start()
            for b in self.bufs:
                req = cam.create_request()
                req.add_buffer(self.stream, b)
                cam.queue_request(req)
        except Exception as exc:
            raise CameraError("打开摄像头失败: %s" % exc)
        self.poll = select.poll()
        self.poll.register(self.cm.event_fd, select.POLLIN)
        self._closed = False

    @staticmethod
    def _pick(cameras, lc):
        """前置 = Location==0（Front）/ Model ov32d40 / id 在 geniqup 上。"""
        for cam in cameras:
            props = cam.properties
            try:
                loc = str(props.get(lc.properties.Location, ""))
                model = str(props.get(lc.properties.Model, ""))
            except Exception:
                loc = model = ""
            if "geniqup" in cam.id or model.lower() == "ov32d40" or loc == "0":
                return cam
        return None

    def _next(self, deadline):
        while True:
            left = deadline - time.time()
            if left <= 0:
                return None
            if not self.poll.poll(int(left * 1000) + 1):
                continue
            for req in self.cm.get_ready_requests():
                return req

    def grab(self, timeout=1.5, avg=1):
        """取帧 → (459x816 灰度, 10bit 原始拜耳 uint16)。"""
        frames = []
        deadline = time.time() + timeout
        stale = 0
        while len(frames) < max(1, avg):
            req = self._next(deadline)
            if req is None:
                break
            try:
                fb = list(req.buffers.values())[0]
                pl = fb.planes[0]
                m = self.maps.get((pl.fd, pl.offset))
                if m is None or pl.length < RAW_BYTES:
                    # 重开摄像头后 libcamera 偶尔会先回一个上一轮会话的旧请求
                    # （fd 已经属于旧的 buffer），跳过它。
                    stale += 1
                    if stale > 10:
                        raise CameraError("连续拿到陈旧缓冲")
                    continue
                base = pl.offset - (pl.offset % self.page)
                view = np.frombuffer(m, dtype=np.uint8, count=RAW_BYTES,
                                     offset=pl.offset - base)
                frames.append(unpack(view))       # unpack 会复制，可安全 requeue
            finally:
                req.reuse()
                self.cam.queue_request(req)
        if not frames:
            raise CameraError("取帧超时")
        if len(frames) == 1:
            raw = frames[0]
        else:
            acc = frames[0].astype(np.uint32)
            for f in frames[1:]:
                acc += f
            raw = (acc // len(frames)).astype(np.uint16)
        return to_gray(raw), raw

    def close(self):
        if getattr(self, "_closed", True):
            return
        self._closed = True
        try:
            self.cam.stop()
        except Exception:
            pass
        try:
            self.cam.release()
        except Exception:
            pass
        for m in getattr(self, "maps", {}).values():
            try:
                m.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ------------------------------------------------------------------ 检测

_cascade = None


def cascade():
    global _cascade
    if _cascade is None:
        _cascade = cv2.CascadeClassifier(CASCADE)
        if _cascade.empty():
            raise RuntimeError("Haar 模型加载失败: %s" % CASCADE)
    return _cascade


def detect(gray, cfg, rotations=None):
    """返回 (k, x, y, w, h, area)；k 是 np.rot90 的转角序号。"""
    cas = cascade()
    min_face = int(cfg["min_face"])
    if rotations is None:
        remembered = int(cfg.get("rotation", 0)) % 4
        rotations = [remembered] + [k for k in range(4) if k != remembered]
    best = None
    for k in rotations:
        img = gray if k == 0 else np.ascontiguousarray(np.rot90(gray, k))
        faces = cas.detectMultiScale(
            img, scaleFactor=float(cfg["scale"]),
            minNeighbors=int(cfg["neighbors"]), minSize=(min_face, min_face))
        if len(faces) == 0:
            continue
        x, y, w, h = max(faces, key=lambda f: int(f[2]) * int(f[3]))
        cand = (k, int(x), int(y), int(w), int(h), int(w) * int(h))
        if best is None or cand[5] > best[5]:
            best = cand
    return best


def rotate(gray, k):
    return gray if k % 4 == 0 else np.ascontiguousarray(np.rot90(gray, k))


def face_patch(gray, rect, k=None):
    """裁人脸 → 128x128 灰度块（稍收边避开背景，再做直方图均衡）。"""
    k = rect[0] if k is None else k
    _, x, y, w, h, _ = rect
    img = rotate(gray, k)
    mx, my = int(w * 0.15), int(h * 0.15)
    x0, y0 = max(0, x + mx), max(0, y + my)
    x1, y1 = min(img.shape[1], x + w - mx), min(img.shape[0], y + h - my)
    patch = img[y0:y1, x0:x1]
    if patch.size == 0:
        patch = img[y:y + h, x:x + w]
    patch = cv2.resize(patch, (FACE_SIZE, FACE_SIZE), interpolation=cv2.INTER_AREA)
    return cv2.equalizeHist(patch)


# ------------------------------------------------------------------ 模型

def new_recognizer():
    return cv2.face.LBPHFaceRecognizer_create(radius=1, neighbors=8,
                                              grid_x=8, grid_y=8)


def train(samples, labels):
    rec = new_recognizer()
    rec.train(samples, np.array(labels, dtype=np.int32))
    return rec


def load_model():
    if not os.path.exists(MODEL):
        return None
    rec = new_recognizer()
    try:
        rec.read(MODEL)
    except Exception:
        return None
    return rec


def model_info():
    if not os.path.exists(MODEL):
        return None
    return {"path": MODEL, "bytes": os.path.getsize(MODEL),
            "mtime": os.path.getmtime(MODEL)}


# ------------------------------------------------------------------ 流程

def enroll(cfg, want=0, report=None):
    """连续取帧录入，返回写好的样本数（失败抛异常）。

    report(n_done, n_want, msg) 由调用方传进度回调（GUI 用）。
    """
    want = int(want or cfg["samples"])
    need = max(5, want - 2)
    os.makedirs(SAMPLE_DIR, exist_ok=True)
    for name in os.listdir(SAMPLE_DIR):
        if name.startswith("face-") and name.endswith(".png"):
            try:
                os.remove(os.path.join(SAMPLE_DIR, name))
            except OSError:
                pass
    samples, labels = [], []
    tries = 0
    max_tries = want * 3
    with Camera(cfg) as cam:
        while len(samples) < want and tries < max_tries:
            tries += 1
            try:
                gray, _ = cam.grab(avg=2)
            except Exception as exc:
                if report:
                    report(len(samples), want, "取帧失败：%s" % exc)
                continue
            rect = detect(gray, cfg)
            if rect is None:
                if report:
                    report(len(samples), want, "没有检测到人脸，请正对摄像头")
                time.sleep(0.25)
                continue
            k, x, y, w, h, area = rect
            patch = face_patch(gray, rect)
            cv2.imwrite(os.path.join(SAMPLE_DIR, "face-%02d.png" % len(samples)), patch)
            samples.append(patch)
            labels.append(0)
            if len(samples) == 1:
                cfg["rotation"] = k % 4
                save_conf(cfg)
            if report:
                report(len(samples), want, "已录入 %d/%d" % (len(samples), want))
            time.sleep(0.25)
    if len(samples) < need:
        raise RuntimeError("录入不足（%d/%d），请靠近一点并保证光线" % (len(samples), need))
    rec = train(samples, labels)
    os.makedirs(DATADIR, exist_ok=True)
    tmp = MODEL + ".tmp"
    rec.save(tmp)
    os.replace(tmp, MODEL)
    os.chmod(MODEL, 0o644)
    cfg["samples"] = want
    cfg["rotation"] = int(cfg.get("rotation", 0)) % 4
    save_conf(cfg)
    log("enroll ok samples=%d rotation=%s" % (len(samples), cfg["rotation"]))
    return len(samples)


def verify(cfg, rec, report=None, avg=0, timeout=None):
    """认证一次：命中返回 (True, conf)；没人脸/超时返回 (False, best)。"""
    avg = int(avg or cfg.get("avg", 3))
    timeout = timeout or 8.0
    deadline = time.time() + timeout
    best = None
    tries = 0
    with Camera(cfg) as cam:
        while time.time() < deadline:
            tries += 1
            try:
                gray, _ = cam.grab(timeout=max(0.3, deadline - time.time()), avg=avg)
            except Exception as exc:
                if report:
                    report("取帧失败：%s" % exc)
                time.sleep(0.2)
                continue
            rect = detect(gray, cfg)
            if rect is None:
                if report:
                    report("未检测到人脸")
                continue
            k, x, y, w, h, area = rect
            label, conf = rec.predict(face_patch(gray, rect))
            if report:
                report("比对距离 %.1f（阈值 %.1f）" % (conf, cfg["threshold"]))
            if best is None or conf < best:
                best = conf
            if conf <= float(cfg["threshold"]):
                log("auth ok conf=%.1f tries=%d rotation=%d" % (conf, tries, k))
                return True, conf
    log("auth fail best=%s tries=%d" % ("%.1f" % best if best is not None else "none", tries))
    return False, best
