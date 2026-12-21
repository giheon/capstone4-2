"""Camera registration and place likeness (core/video/registration.py)."""

import cv2
import numpy as np
import pytest

from privframe.core.video import registration as reg


def scene(seed: int = 0, size=(720, 1280)) -> np.ndarray:
    """A textured grey still with corners for SIFT."""
    rng = np.random.default_rng(seed)
    image = cv2.GaussianBlur(rng.integers(0, 255, size, dtype=np.uint8), (0, 0), 2)
    for _ in range(60):
        x, y = int(rng.integers(0, size[1] - 80)), int(rng.integers(0, size[0] - 80))
        cv2.rectangle(image, (x, y), (x + int(rng.integers(10, 80)), y + int(rng.integers(10, 80))), int(rng.integers(0, 255)), -1)
    return image


def similarity(dx: float, dy: float, angle: float = 0.0, scale: float = 1.0, centre=(640, 360)) -> np.ndarray:
    matrix = cv2.getRotationMatrix2D(centre, angle, scale)
    matrix[:, 2] += (dx, dy)
    return matrix


def view(image: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    return cv2.warpAffine(image, matrix, (image.shape[1], image.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def error(found: np.ndarray, true: np.ndarray) -> float:
    corners = np.array([[200, 150, 1], [1080, 150, 1], [200, 570, 1], [1080, 570, 1]], float)
    return float(np.abs(corners @ found.T - corners @ true.T).max())


@pytest.mark.parametrize("move", [(12.0, -7.0, 0.0, 1.0), (-40.0, 25.0, 3.0, 1.05), (5.0, 5.0, -2.0, 0.93)])
def test_a_camera_move_is_recovered_within_a_pixel(move):
    a = scene()
    true = similarity(*move)
    found = reg.register(a, view(a, true))
    assert found.valid and error(found.matrix, true) < 1.0


def test_the_answer_is_the_same_every_time():
    a = scene(1)
    b = view(a, similarity(20, 10, 2, 1.02))
    first, second = reg.register(a, b), reg.register(a, b)
    assert np.array_equal(first.matrix, second.matrix) and first.inliers == second.inliers


def test_two_unrelated_images_are_unverifiable_not_a_guess():
    assert not reg.register(scene(2), scene(3)).valid
    assert not reg.register(np.full((720, 1280), 128, np.uint8), scene(4)).valid  # nothing to match


def test_points_inside_masks_are_not_used():
    a = scene(5)
    b = a.copy()
    b[100:400, 300:800] = np.roll(a[100:400, 300:800], 30, axis=1)  # something moved inside this box
    found = reg.register(a, b, masks_a=[(300, 100, 500, 300)], masks_b=[(300, 100, 500, 300)])
    assert found.valid and error(found.matrix, reg.IDENTITY) < 0.5


def test_compose_and_move_box():
    first, then = similarity(10, 0), similarity(0, -5, 0, 2.0, centre=(0, 0))
    both = reg.compose(first, then)
    point = np.array([100.0, 50.0, 1.0])
    assert np.allclose(both @ point, then @ np.append(first @ point, 1.0))
    assert reg.move_box(similarity(10, 20), (100, 100, 40, 60)) == pytest.approx((110, 120, 40, 60))
    x, y, w, h = reg.move_box(similarity(0, 0, 0, 2.0, centre=(0, 0)), (100, 100, 40, 60))
    assert (w, h) == pytest.approx((80, 120)) and (x + w / 2, y + h / 2) == pytest.approx((240, 260))


def test_likeness_finds_the_same_place_and_not_another():
    a = scene(6)
    box = (500.0, 300.0, 60.0, 80.0)
    reference = reg.patch(a, box)
    moved = view(a, similarity(7, -4))
    assert reg.likeness(moved, reg.move_box(similarity(7, -4), box), reference) > 0.95
    assert reg.likeness(a, (900.0, 100.0, 60.0, 80.0), reference) < 0.5
    assert reg.likeness(a, (1250.0, 300.0, 60.0, 80.0), reference) is None  # the search leaves the image
    assert reg.patch(a, (-5.0, 0.0, 60.0, 80.0)) is None
