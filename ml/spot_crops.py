"""
Cut a parking space out of a frame, so training and inference crop spots the same way.

prepare_pklot.py uses these to build the training crops, and elevated.py uses them to crop each
spot of a live frame before classifying it. Keep them in one place so the two can't drift apart.
"""

import cv2
import numpy as np

CROP_SIZE = 96  # pixels on each side, the size prepare_pklot.py used for its training crops


def order_corners(corners):
    """Order four corners top-left, top-right, bottom-right, bottom-left so the warp is upright."""
    corners = np.asarray(corners, dtype=np.float32)
    by_y = corners[np.argsort(corners[:, 1])]
    top = by_y[:2][np.argsort(by_y[:2, 0])]
    bottom = by_y[2:][np.argsort(by_y[2:, 0])[::-1]]
    return np.vstack([top, bottom]).astype(np.float32)


def crop_space(image, corners, size=CROP_SIZE):
    """Warp one parking space, given as four pixel corners, to a size x size square."""
    target = np.array([[0, 0], [size, 0], [size, size], [0, size]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(order_corners(corners), target)
    return cv2.warpPerspective(image, matrix, (size, size))
