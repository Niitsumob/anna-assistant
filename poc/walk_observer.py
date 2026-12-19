"""只读对照：跟踪头顶双条与背景，不持有控制器，不参与换向。"""
import cv2
import numpy as np


def player_x(frame):
    """720p 下找头顶绿血条、蓝条左端的交叠列。遮挡或多人时不猜。"""
    roi = frame[110:551, :, :3]
    hp = cv2.inRange(roi, (0, 150, 48), (45, 250, 165))
    mp = cv2.inRange(roi, (210, 160, 0), (255, 215, 34))
    lines = hp[:-3] & mp[3:]
    lines = cv2.dilate(lines, np.ones((2, 4), np.uint8))
    candidates = []
    for contour in cv2.findContours(lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if not (5 <= w <= 25 and 2 <= h <= 5 and x > 2 and x+48 < roi.shape[1]):
            continue
        # 半像素位置会使黑色分隔线变浅，取相邻三行中最暗的一行。
        if roi[y+1:y+4, x:x+48].mean(axis=(1, 2)).min() < 79:
            candidates.append(x+25)
    return candidates[0] if len(candidates) == 1 else None


def sample(frame):
    if frame.shape[:2] != (720, 1280):
        frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    small = cv2.resize(frame[100:548, 272:1216, :3], (472, 224), interpolation=cv2.INTER_AREA)
    return player_x(frame), cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def background_dx(a, b):
    """只采用分布在多个区域且往返跟踪一致的背景点，返回原图像素。"""
    points = cv2.goodFeaturesToTrack(a, 100, .012, 10)
    if points is None or len(points) < 12:
        return None
    next_points, ok, err = cv2.calcOpticalFlowPyrLK(a, b, points, None)
    back, valid, _ = cv2.calcOpticalFlowPyrLK(b, a, next_points, None)
    keep = (ok & valid).ravel().astype(bool) & (err.ravel() < 15)
    keep &= np.linalg.norm((points-back).reshape(-1, 2), axis=1) < 1.5
    if keep.sum() < 12:
        return None
    delta = (next_points-points)[keep, 0]
    center = np.median(delta, axis=0)
    inliers = np.linalg.norm(delta-center, axis=1) < 3
    if inliers.sum() < max(12, len(delta)*.65):
        return None
    if np.ptp(points[keep, 0, 0][inliers]) < a.shape[1]*.45:
        return None
    return round(2*float(center[0]), 1)


def compare(previous, current):
    x1, a = previous
    x2, b = current
    dx = x2-x1 if x1 is not None and x2 is not None else None
    bg = background_dx(a, b)
    if any(v is not None and abs(v) >= 8 for v in (dx, bg)):
        state = "移动"
    elif dx is not None and bg is not None and max(abs(dx), abs(bg)) <= 3:
        state = "疑似静止"
    else:
        state = "不确定"
    return state, dx, bg
