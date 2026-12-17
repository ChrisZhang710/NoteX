"""GPU 捲頁翻書動畫（QOpenGLWidget + GLSL 3.3）。

原理（圓柱捲頁）：
    頁面切成 N×N 的網格。翻頁時有一條「捲曲軸」：軸的法向量 n 指向被拉起的書角。
    每個頂點到軸的有號距離 d = dot(p - A, n)：
      d <= 0         ：還平貼在桌上
      0 < d < πr     ：捲到半徑 r 的圓柱上，角度 θ = d / r，抬高 z = r(1 - cos θ)
      d >= πr        ：已經翻過去，平貼在圓柱頂端（z = 2r），往回疊在頁面上方
    翻過去的部分是紙的背面（gl_FrontFacing 為 false），畫成淡淡透出正面字的紙色。
    底下那頁（下一頁）先畫，並在捲曲軸附近加一道陰影。

拖曳：滑鼠按住書角拉動，捲曲軸 = 書角 C 與滑鼠 M 連線的中垂線，n = normalize(C - M)。
放開時若滑鼠已過頁面中線就完成翻頁，否則彈回。鍵盤翻頁用同一套動畫自動跑完。

座標：頁面空間以像素計、左上為原點、y 向下。uv (0,0) = 頁面左上 = QImage 第一列，所以貼圖不用翻轉。

這個元件只管「兩張圖片之間的翻頁動畫」。哪一頁要顯示、渲染解析度、縮放平移由閱讀器（M2）決定：
    widget.setPages(front=目前頁 QImage, under=下一頁 QImage)
    widget.turnForward() / widget.turnBackward(prev_image)
放大超過「適合寬度」時，閱讀器應該停用捲頁（setCurlEnabled(False)），避免平移被當成翻頁。
"""

from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QSurfaceFormat, QVector3D
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture,
                              QOpenGLVertexArrayObject)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

# PySide6 沒有匯出 GL 常數，這裡自己定義需要的幾個。
GL_COLOR_BUFFER_BIT = 0x4000
GL_DEPTH_BUFFER_BIT = 0x0100
GL_DEPTH_TEST = 0x0B71
GL_TRIANGLES = 0x0004
GL_FLOAT = 0x1406
GL_LEQUAL = 0x0203
GL_MULTISAMPLE = 0x809D

GRID = 128  # 每邊網格數；128×128 約 10 萬頂點，內顯也輕鬆。64 時捲曲邊緣會出現鋸齒

VERT_SRC = """
#version 330 core
layout(location = 0) in vec2 aPos;          // 0..1，頁面正規化座標
uniform vec2 uPageSize;                      // 頁面像素大小
uniform vec2 uOrigin;                        // 頁面左上角在視窗中的位置
uniform vec2 uView;                          // 視窗像素大小
uniform vec2 uAxisPoint;                     // 捲曲軸上的一點（頁面空間）
uniform vec2 uAxisNormal;                    // 指向被拉起那側的單位向量
uniform float uRadius;
uniform int uCurl;                           // 0 = 平放
uniform int uIsUnder;                        // 1 = 底下那頁（永遠平放）
uniform float uZBias;
out vec2 vUV;
out float vShade;
out float vDist;
const float PI = 3.14159265;
void main() {
    vec2 p = aPos * uPageSize;
    vUV = aPos;
    float d = dot(p - uAxisPoint, uAxisNormal);
    vDist = d;
    vec3 pos = vec3(p, 0.0);
    vShade = 1.0;
    if (uCurl == 1 && uIsUnder == 0 && d > 0.0) {
        vec2 base = p - uAxisNormal * d;
        float halfC = PI * uRadius;
        if (d < halfC) {
            float th = d / uRadius;
            pos.xy = base + uAxisNormal * (uRadius * sin(th));
            pos.z = uRadius * (1.0 - cos(th));
            vShade = 0.55 + 0.45 * abs(cos(th));
        } else {
            pos.xy = base - uAxisNormal * (d - halfC);
            pos.z = 2.0 * uRadius;
            vShade = 0.97;
        }
    }
    // 以視窗中心做輕微透視，讓抬起的紙看起來靠近一點
    vec2 v = uOrigin + pos.xy;
    vec2 c = uView * 0.5;
    float k = 2400.0 / (2400.0 - pos.z);
    v = c + (v - c) * k;
    float zn = -pos.z / (4.0 * uRadius + 1.0) * 0.5 + uZBias;
    gl_Position = vec4(v.x / uView.x * 2.0 - 1.0, 1.0 - v.y / uView.y * 2.0, zn, 1.0);
}
"""

FRAG_SRC = """
#version 330 core
in vec2 vUV;
in float vShade;
in float vDist;
uniform sampler2D uTex;
uniform int uIsUnder;
uniform int uCurl;
uniform float uShadowWidth;
uniform vec3 uPaper;                         // 紙背的顏色
out vec4 fragColor;
void main() {
    vec3 c = texture(uTex, vUV).rgb;
    if (uIsUnder == 1) {
        float sh = (uCurl == 1 && vDist > 0.0) ? 0.6 * exp(-vDist / uShadowWidth) : 0.0;
        fragColor = vec4(c * (1.0 - sh), 1.0);
        return;
    }
    if (!gl_FrontFacing) {
        c = mix(uPaper, c, 0.10);   // 紙背：淡淡透出正面的字
    }
    fragColor = vec4(c * vShade, 1.0);
}
"""


def _grid_vertices(n: int) -> np.ndarray:
    """產生 n×n 網格的三角形頂點（不用索引），逆時針為正面。"""
    xs = np.linspace(0.0, 1.0, n + 1, dtype=np.float32)
    tris = []
    for j in range(n):
        for i in range(n):
            a = (xs[i], xs[j]); b = (xs[i + 1], xs[j]); c = (xs[i], xs[j + 1]); d = (xs[i + 1], xs[j + 1])
            tris.extend([a, c, b, b, c, d])
    return np.asarray(tris, dtype=np.float32)


def default_surface_format(vsync: bool = True) -> QSurfaceFormat:
    """在建立 QApplication 之前呼叫 QSurfaceFormat.setDefaultFormat(default_surface_format())。"""
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    fmt.setSwapInterval(1 if vsync else 0)
    return fmt


def same_shape(a: QImage, b: QImage) -> bool:
    """長寬比差不到 1%（渲染取整數的誤差以內）。"""
    return abs(a.width() * b.height() - b.width() * a.height()) < 0.01 * a.width() * b.height()


def fit_into(img: QImage, aspect: float) -> QImage:
    """把圖放進指定長寬比的底（桌面色），置中、不變形。"""
    w, h = img.width(), img.height()
    out = QImage(max(w, round(h * aspect)), max(h, round(w / aspect)), QImage.Format.Format_RGB32)
    out.fill(QColor("#33363B"))
    p = QPainter(out)
    p.drawImage((out.width() - w) // 2, (out.height() - h) // 2, img)
    p.end()
    return out


class PageCurlWidget(QOpenGLWidget):
    turnFinished = Signal(int)  # +1 往後翻完、-1 往前翻完
    turnCancelled = Signal()
    glFailed = Signal(str)      # 顯示卡不支援時發出，閱讀器應改用 2D 備援
    prevRequested = Signal()    # 點了頁面左緣（上一頁要由閱讀器提供圖，所以只發訊號）
    nextUnavailable = Signal()  # 點了右緣或拖書角，但下一頁還沒準備好（或已是最後一頁）
    centerClicked = Signal()    # 點了頁面中間（閱讀器可用來切換工具列）

    TEX_CACHE = 6               # GPU 貼圖快取幾頁（依 key）
    CLICK_ZONE = 0.22           # 左右邊緣各多寬算「點邊緣翻頁」

    def __init__(self, parent=None):
        super().__init__(parent)
        self._front: QImage | None = None
        self._under: QImage | None = None
        self._tex_front: QOpenGLTexture | None = None
        self._tex_under: QOpenGLTexture | None = None
        self._front_key = None      # 有 key 的頁面貼圖會快取，翻頁後不必重新上傳
        self._under_key = None
        self._tex_cache: dict = {}  # key -> QOpenGLTexture（依使用順序，最舊的先丟）
        self._press: tuple[QPointF, float] | None = None
        self._drag_start: QPointF | None = None
        self._drop_cached = False
        self._dirty_tex = False
        self._prog: QOpenGLShaderProgram | None = None
        self._vbo: QOpenGLBuffer | None = None
        self._vao: QOpenGLVertexArrayObject | None = None
        self._nverts = 0
        self.background = QColor(59, 62, 68)  # 背景圖還沒好時的底色
        # 背景（桌面、書的厚度、投影）：由外面給一個畫法 fn(painter, 整個元件的範圍, 頁面範圍或 None)，
        # 畫成一張貼圖當最底層。大小或 background_key 變了才重畫。
        self.paint_background = None
        self.background_key = None
        self._tex_bg: QOpenGLTexture | None = None
        self._bg_state = None
        self.curl_enabled = True
        self.turn_duration = 0.45  # 秒；0 表示不要動畫
        self.paper_back = (0.975, 0.965, 0.94)  # 紙背的顏色（RGB 0–1），跟著紙張顏色換
        # 捲頁狀態
        self._corner = QPointF()       # 被拉起的書角（頁面空間）
        self._mouse = QPointF()        # 目前拉到哪
        self._curling = False
        self._dragging = False
        self._anim: dict | None = None
        self._direction = 1
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._animate)
        # 量測
        self.frame_times: list[float] = []
        self._last_frame = None

    # ---- 對外介面 --------------------------------------------------------
    def setPages(self, front: QImage, under: QImage | None = None, front_key=None, under_key=None) -> None:
        """設定目前頁與下一頁。給 key（例如 (頁序, 渲染解析度)）時貼圖會快取，同一張圖不會重複上傳。"""
        self._front, self._under = front, under
        self._front_key, self._under_key = front_key, under_key
        self._dirty_tex = True
        self.update()

    def forgetTextures(self) -> None:
        """換書或重新渲染（解析度改變）時呼叫，丟掉所有快取的貼圖。"""
        self._drop_cached = True
        self._dirty_tex = True
        self.update()

    def clear(self) -> None:
        """不顯示任何頁面（換書、頁面還在渲染時）。"""
        self._front, self._under = None, None
        self._anim, self._dragging, self._curling = None, False, False
        self._timer.stop()
        self._dirty_tex = True
        self.update()

    def setCurlEnabled(self, on: bool) -> None:
        self.curl_enabled = on

    def isAnimating(self) -> bool:
        return self._anim is not None or self._dragging

    def turnForward(self) -> None:
        """自動翻到下一頁（需要 under 已經是下一頁）。"""
        if self._under is None or self.isAnimating():
            return
        w, h = self._page_size()
        self._direction = 1
        self._corner = QPointF(w, h)
        self._start_anim(QPointF(w - 1, h - 1), QPointF(-w * 1.05, h * 0.92), finish=True)

    def turnBackward(self, prev: QImage, prev_key=None) -> None:
        """自動翻回上一頁：上一頁從左側捲回來蓋住目前頁。"""
        if self.isAnimating():
            return
        current, current_key = self._front, self._front_key
        self.setPages(prev, current, prev_key, current_key)
        w, h = self._page_size()
        self._direction = -1
        self._corner = QPointF(w, h)
        self._start_anim(QPointF(-w * 1.05, h * 0.92), QPointF(w - 1, h - 1), finish=True)

    # ---- 版面 -----------------------------------------------------------
    def _page_aspect(self) -> float:
        img = self._front
        return img.width() / img.height() if img is not None and img.height() else 0.707

    def _page_rect(self) -> tuple[float, float, float, float]:
        """頁面在視窗中的位置（置中、留邊）：x, y, w, h。"""
        vw, vh = self.width(), self.height()
        margin = 24
        aw, ah = vw - 2 * margin, vh - 2 * margin
        aspect = self._page_aspect()
        if aw / ah > aspect:
            h = ah; w = h * aspect
        else:
            w = aw; h = w / aspect
        return (vw - w) / 2, (vh - h) / 2, w, h

    def _page_size(self) -> tuple[float, float]:
        _, _, w, h = self._page_rect()
        return w, h

    def _to_page(self, pos: QPointF) -> QPointF:
        x, y, _, _ = self._page_rect()
        return QPointF(pos.x() - x, pos.y() - y)

    # ---- OpenGL ----------------------------------------------------------
    def initializeGL(self) -> None:
        try:
            prog = QOpenGLShaderProgram(self)
            ok = prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERT_SRC)
            ok = ok and prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, FRAG_SRC)
            ok = ok and prog.link()
            if not ok:
                raise RuntimeError(prog.log())
            self._prog = prog
            # PySide6 6.12 的 setUniformValue 不接受字串名稱（只收 bytes 或位置），統一先查位置。
            self._loc = {name: prog.uniformLocation(name) for name in (
                "uPageSize", "uOrigin", "uView", "uAxisPoint", "uAxisNormal", "uRadius", "uCurl",
                "uIsUnder", "uZBias", "uTex", "uShadowWidth", "uPaper")}
            verts = _grid_vertices(GRID)
            self._nverts = len(verts)
            self._vao = QOpenGLVertexArrayObject(self)
            self._vao.create()
            self._vao.bind()
            self._vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            self._vbo.create()
            self._vbo.bind()
            data = verts.tobytes()
            self._vbo.allocate(data, len(data))
            prog.bind()
            prog.enableAttributeArray(0)
            prog.setAttributeBuffer(0, GL_FLOAT, 0, 2, 8)
            self._vao.release()
            # 關閉視窗時 GL context 會先消失，之後 Python 才回收貼圖，Qt 就會警告
            # 「QOpenGLTexturePrivate::destroy() called without a current context」。
            # 所以在 context 消失前，趁它還在時主動釋放所有 GPU 資源。
            self.context().aboutToBeDestroyed.connect(self._release_gl)
        except Exception as exc:  # 顯示卡或驅動不支援 GL 3.3
            self.glFailed.emit(str(exc))

    def _release_gl(self) -> None:
        self.makeCurrent()
        for tex in {id(t): t for t in (self._tex_front, self._tex_under, self._tex_bg, *self._tex_cache.values())
                    if t is not None}.values():
            tex.destroy()
        self._tex_front = self._tex_under = self._tex_bg = None
        self._bg_state = None
        self._tex_cache = {}
        self._dirty_tex = self._front is not None  # 萬一 context 重建（視窗換螢幕），重新上傳
        if self._vbo is not None:
            self._vbo.destroy()
        if self._vao is not None:
            self._vao.destroy()
            self._vao.setParent(None)
        if self._prog is not None:
            self._prog.setParent(None)  # 交給 Python 回收，趁 context 還在時刪掉 GL program
        self._vbo = self._vao = self._prog = None
        self.doneCurrent()

    def _upload_textures(self) -> None:
        """在 paintGL 裡（context 已是目前的）呼叫：準備 front / under 兩張貼圖。"""
        cached = set(map(id, self._tex_cache.values()))
        for tex in (self._tex_front, self._tex_under):  # 沒有 key 的舊貼圖用完就丟
            if tex is not None and id(tex) not in cached:
                tex.destroy()
        if self._drop_cached:
            for tex in self._tex_cache.values():
                tex.destroy()
            self._tex_cache = {}
            self._drop_cached = False
        self._tex_front = self._texture_for(self._front, self._front_key)
        under, under_key = self._under, self._under_key
        if under is not None and self._front is not None and not same_shape(under, self._front):
            under = fit_into(under, self._page_aspect())  # 底下那頁畫在目前頁的框裡，比例不同會被拉變形
            under_key = None if under_key is None else (under_key, "fit", round(self._page_aspect(), 3))
        self._tex_under = self._texture_for(under, under_key)
        keep = {self._front_key, under_key}
        while len(self._tex_cache) > self.TEX_CACHE:
            old = next((k for k in self._tex_cache if k not in keep), None)
            if old is None:
                break
            self._tex_cache.pop(old).destroy()
        self._dirty_tex = False

    def _texture_for(self, img: QImage | None, key) -> QOpenGLTexture | None:
        if key is None:
            return self._make_tex(img)
        tex = self._tex_cache.pop(key, None)  # pop 再放回 = 移到「最近使用」
        if tex is None:
            tex = self._make_tex(img)
            if tex is None:
                return None
        self._tex_cache[key] = tex
        return tex

    @staticmethod
    def _make_tex(img: QImage | None) -> QOpenGLTexture | None:
        if img is None or img.isNull():
            return None
        tex = QOpenGLTexture(img.convertToFormat(QImage.Format.Format_RGBA8888))
        tex.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
        tex.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        return tex

    def paintGL(self) -> None:
        now = time.perf_counter()
        if self._last_frame is not None and self._curling:  # 只量捲頁動畫中的幀（靜止時不會連續重畫）
            self.frame_times.append(now - self._last_frame)
            if len(self.frame_times) > 4000:  # 只留最近的，長時間閱讀不累積
                del self.frame_times[:2000]
        self._last_frame = now

        f = self.context().functions()
        bg = self.background
        f.glClearColor(bg.redF(), bg.greenF(), bg.blueF(), 1.0)
        f.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        if self._prog is None:
            return
        dpr = self.devicePixelRatioF()
        f.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))
        self._draw_background(f)
        if self._front is None or self._front.isNull():
            return
        if self._dirty_tex:
            self._upload_textures()
        f.glEnable(GL_DEPTH_TEST)
        f.glDepthFunc(GL_LEQUAL)

        x, y, w, h = self._page_rect()
        prog = self._prog
        prog.bind()
        self._set("uView", float(self.width()), float(self.height()))
        self._set("uOrigin", float(x), float(y))
        self._set("uPageSize", float(w), float(h))
        self._set("uTex", 0)
        self._set("uShadowWidth", float(w * 0.08))
        self._set("uPaper", QVector3D(*self.paper_back))
        curl = 1 if (self._curling and self.curl_enabled) else 0
        axis_point, normal, radius = self._axis()
        self._set("uAxisPoint", axis_point)
        self._set("uAxisNormal", normal)
        self._set("uRadius", float(radius))

        self._vao.bind()
        if curl and self._tex_under is not None:
            # 底下那頁：平放（頂點著色器看到 uIsUnder=1 不位移），片段著色器依 vDist 畫捲曲軸陰影；
            # 深度往後推，確保永遠在捲起的紙下面。
            self._set("uIsUnder", 1)
            self._set("uCurl", 1)
            self._set("uZBias", 0.6)
            self._tex_under.bind(0)
            f.glDrawArrays(GL_TRIANGLES, 0, self._nverts)
        self._set("uIsUnder", 0)
        self._set("uCurl", curl)
        self._set("uZBias", 0.0)
        self._tex_front.bind(0)
        f.glDrawArrays(GL_TRIANGLES, 0, self._nverts)
        self._vao.release()

    def _draw_background(self, f) -> None:
        """最底層：把背景貼圖鋪滿整個元件（用同一支著色器畫一張「平放、不捲」的大頁）。"""
        if self.paint_background is None:
            return
        has_page = self._front is not None and not self._front.isNull()
        rect = self._page_rect() if has_page else None
        state = (self.width(), self.height(), self.devicePixelRatioF(), rect, self.background_key)
        if state != self._bg_state:
            self._bg_state = state
            if self._tex_bg is not None:
                self._tex_bg.destroy()
            self._tex_bg = self._make_tex(self._background_image(rect))
        if self._tex_bg is None:
            return
        f.glDisable(GL_DEPTH_TEST)
        self._prog.bind()
        self._set("uView", float(self.width()), float(self.height()))
        self._set("uOrigin", 0.0, 0.0)
        self._set("uPageSize", float(self.width()), float(self.height()))
        self._set("uTex", 0)
        self._set("uIsUnder", 1)
        self._set("uCurl", 0)
        self._set("uRadius", 1.0)
        self._set("uZBias", 0.9)
        self._vao.bind()
        self._tex_bg.bind(0)
        f.glDrawArrays(GL_TRIANGLES, 0, self._nverts)
        self._vao.release()

    def _background_image(self, rect) -> QImage:
        dpr = self.devicePixelRatioF()
        img = QImage(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)), QImage.Format.Format_RGB32)
        img.setDevicePixelRatio(dpr)
        img.fill(self.background)
        p = QPainter(img)
        self.paint_background(p, QRectF(0, 0, self.width(), self.height()), QRectF(*rect) if rect else None)
        p.end()
        return img

    def _set(self, name: str, *values) -> None:
        loc = self._loc[name]
        if len(values) == 1 and isinstance(values[0], float):
            # 陷阱：PySide6 6.12 的 setUniformValue(int, float) 會選錯多載，float uniform 永遠是 0
            #（結果是圓柱半徑為 0、變成平摺、邊緣 z-fighting 鋸齒）。直接呼叫 glUniform1f。
            self.context().functions().glUniform1f(loc, values[0])
        else:
            self._prog.setUniformValue(loc, *values)

    def _constrained_mouse(self) -> QPointF:
        """書頁被書脊（左邊緣）固定：書角離同一側書脊端點不能超過頁寬，
        離另一側書脊端點不能超過對角線長。否則紙會被「拉出」書本外。"""
        w, h = self._page_size()
        c, m = self._corner, QPointF(self._mouse)
        near = QPointF(0.0, c.y())
        far = QPointF(0.0, h - c.y())
        for anchor, limit in ((near, w), (far, math.hypot(w, h))):
            dx, dy = m.x() - anchor.x(), m.y() - anchor.y()
            dist = math.hypot(dx, dy)
            if dist > limit:
                m = QPointF(anchor.x() + dx * limit / dist, anchor.y() + dy * limit / dist)
        return m

    def _axis(self):
        from PySide6.QtGui import QVector2D

        c, m = self._corner, self._constrained_mouse()
        dx, dy = c.x() - m.x(), c.y() - m.y()
        dist = math.hypot(dx, dy)
        if dist < 1e-3:
            return QVector2D(c.x() + 10, c.y() + 10), QVector2D(1, 0), 1.0
        nx, ny = dx / dist, dy / dist
        w, _ = self._page_size()
        # 拉得越遠圓柱越細，翻完時接近平摺
        radius = max(w * 0.04, w * 0.12 * (1.0 - min(dist / (2 * w), 0.9)))
        mid = QPointF((c.x() + m.x()) / 2, (c.y() + m.y()) / 2)
        return QVector2D(mid.x(), mid.y()), QVector2D(nx, ny), radius

    # ---- 動畫 -----------------------------------------------------------
    def _start_anim(self, start: QPointF, end: QPointF, finish: bool) -> None:
        if self.turn_duration <= 0 or not self.curl_enabled:
            self._mouse = end
            self._end_turn(finish)
            return
        self._mouse = start
        self._curling = True
        self._last_frame = None  # 量測：不要把動畫開始前的靜止時間算成一幀
        self._anim = {"start": QPointF(start), "end": QPointF(end), "t0": time.perf_counter(), "finish": finish}
        self._timer.start()

    def _animate(self) -> None:
        a = self._anim
        if a is None:
            self._timer.stop()
            return
        t = (time.perf_counter() - a["t0"]) / self.turn_duration
        if t >= 1.0:
            self._mouse = a["end"]
            self._anim = None
            self._timer.stop()
            self._end_turn(a["finish"])
            return
        e = 1 - (1 - t) ** 3  # ease-out cubic
        s, en = a["start"], a["end"]
        # 路徑稍微往上拱，像手把書角掀起再放下
        lift = math.sin(math.pi * e) * self._page_size()[1] * 0.12
        self._mouse = QPointF(s.x() + (en.x() - s.x()) * e, s.y() + (en.y() - s.y()) * e - lift)
        self.update()

    def _end_turn(self, finish: bool) -> None:
        self._curling = False
        if finish and self._direction == 1 and self._under is not None:
            self.setPages(self._under, None, self._under_key, None)
            self.turnFinished.emit(1)
        elif finish and self._direction == -1:
            self.setPages(self._front, None, self._front_key, None)
            self.turnFinished.emit(-1)
        else:
            self.turnCancelled.emit()
        self.update()

    # ---- 滑鼠：拖曳書角捲頁、點邊緣翻頁 ------------------------------------------
    # 按下右半邊不會立刻掀起：移動超過 6 px 才開始捲，否則放開時當成「點一下」。
    def mousePressEvent(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(ev)
        self._press = (QPointF(ev.position()), time.perf_counter())
        p = self._to_page(ev.position())
        w, _ = self._page_size()
        can_drag = self.curl_enabled and not self.isAnimating() and self._under is not None and p.x() >= w * 0.6
        self._drag_start = QPointF(p) if can_drag else None

    def mouseMoveEvent(self, ev) -> None:
        if self._dragging:
            self._mouse = self._to_page(ev.position())
            self.update()
        elif self._press is not None and self._drag_start is not None:
            if (ev.position() - self._press[0]).manhattanLength() > 6:
                self._begin_drag(self._drag_start)
                self._mouse = self._to_page(ev.position())
                self.update()
        else:
            super().mouseMoveEvent(ev)

    def _begin_drag(self, p: QPointF) -> None:
        w, h = self._page_size()
        self._drag_start = None
        self._direction = 1
        self._corner = QPointF(w, h if p.y() > h / 2 else 0.0)  # 按在下半部拉下角，上半部拉上角
        self._mouse = p
        self._dragging = True
        self._curling = True

    def mouseReleaseEvent(self, ev) -> None:
        press, self._press = self._press, None
        self._drag_start = None
        if self._dragging:
            self._finish_drag()
            return
        if press is not None and ev.button() == Qt.MouseButton.LeftButton:
            moved = (ev.position() - press[0]).manhattanLength()
            if moved <= 6 and time.perf_counter() - press[1] < 0.5:
                self._click(self._to_page(ev.position()))
        super().mouseReleaseEvent(ev)

    def _click(self, p: QPointF) -> None:
        """點一下：左右邊緣翻頁，中間交給閱讀器。"""
        if self.isAnimating():
            return
        w, _ = self._page_size()
        if p.x() > w * (1 - self.CLICK_ZONE):
            if self._under is not None and self.curl_enabled:
                self.turnForward()
            else:
                self.nextUnavailable.emit()
        elif p.x() < w * self.CLICK_ZONE:
            self.prevRequested.emit()
        else:
            self.centerClicked.emit()

    def _finish_drag(self) -> None:
        """放開拖曳：拉過頁面中線就翻過去，否則彈回。"""
        self._dragging = False
        w, h = self._page_size()
        if self._mouse.x() < w * 0.5:
            self._start_anim(self._mouse, QPointF(-w * 1.05, self._corner.y() * 0.92 + h * 0.04), finish=True)
        else:
            self._start_anim(self._mouse, QPointF(self._corner.x() - 1, self._corner.y() - 1), finish=False)
