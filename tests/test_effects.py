import numpy as np
import pytest

from effects.video_effects import BlurEffect, ColorCorrectionEffect
from effects.audio_effects import GainEffect, HighPassEffect, EchoEffect

SR = 44100


@pytest.fixture
def frame():
    rng = np.random.default_rng(0)
    return rng.integers(0, 256, (48, 64, 3), dtype=np.uint8)


@pytest.fixture
def samples():
    t = np.arange(SR) / SR
    return (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)


# ---------- BlurEffect ----------

def test_blur_keeps_shape_and_dtype(frame):
    result = BlurEffect().apply(frame, {"intensity": 3})
    assert result.shape == frame.shape
    assert result.dtype == frame.dtype


def test_blur_does_not_modify_original(frame):
    original = frame.copy()
    BlurEffect().apply(frame, {"intensity": 3})
    assert np.array_equal(frame, original)


def test_blur_reduces_variation(frame):
    result = BlurEffect().apply(frame, {"intensity": 5})
    assert result.std() < frame.std()


def test_blur_zero_intensity_is_identity(frame):
    result = BlurEffect().apply(frame, {"intensity": 0})
    assert np.array_equal(result, frame)


def test_blur_invalid_inputs(frame):
    with pytest.raises(ValueError):
        BlurEffect().apply(None)
    with pytest.raises(TypeError):
        BlurEffect().apply("not a frame")
    with pytest.raises(TypeError):
        BlurEffect().apply(frame, {"intensity": 2.5})
    with pytest.raises(ValueError):
        BlurEffect().apply(frame, {"intensity": -1})


# ---------- ColorCorrectionEffect ----------

def test_color_keeps_shape_and_dtype(frame):
    result = ColorCorrectionEffect().apply(frame, {"brightness": 20})
    assert result.shape == frame.shape
    assert result.dtype == frame.dtype


def test_color_does_not_modify_original(frame):
    original = frame.copy()
    ColorCorrectionEffect().apply(frame, {"brightness": 50, "contrast": 1.5})
    assert np.array_equal(frame, original)


def test_color_default_params_is_identity(frame):
    result = ColorCorrectionEffect().apply(frame)
    assert np.array_equal(result, frame)


def test_color_brightness_increases_mean(frame):
    result = ColorCorrectionEffect().apply(frame, {"brightness": 40})
    assert result.mean() > frame.mean()


def test_color_invalid_inputs(frame):
    with pytest.raises(ValueError):
        ColorCorrectionEffect().apply(None)
    with pytest.raises(TypeError):
        ColorCorrectionEffect().apply(frame, {"brightness": "high"})
    with pytest.raises(ValueError):
        ColorCorrectionEffect().apply(frame, {"contrast": -1})


# ---------- GainEffect ----------

def test_gain_positive_increases_amplitude(samples):
    result = GainEffect().apply(samples, {"gain_db": 6, "sample_rate": SR})
    assert np.abs(result).max() > np.abs(samples).max()


def test_gain_does_not_modify_original(samples):
    original = samples.copy()
    GainEffect().apply(samples, {"gain_db": 6, "sample_rate": SR})
    assert np.array_equal(samples, original)


def test_gain_invalid_inputs(samples):
    with pytest.raises(ValueError):
        GainEffect().apply(None)
    with pytest.raises(TypeError):
        GainEffect().apply(samples, {"gain_db": "loud"})


# ---------- HighPassEffect ----------

def test_highpass_removes_low_frequency():
    t = np.arange(SR) / SR
    rumble = (0.5 * np.sin(2 * np.pi * 30 * t)).astype(np.float32)
    result = HighPassEffect().apply(rumble, {"cutoff_hz": 200, "sample_rate": SR})
    assert np.abs(result).max() < np.abs(rumble).max() * 0.5


def test_highpass_invalid_cutoff(samples):
    with pytest.raises(ValueError):
        HighPassEffect().apply(samples, {"cutoff_hz": 0})


# ---------- EchoEffect ----------

def test_echo_adds_delayed_copy():
    beep = np.zeros(SR, dtype=np.float32)
    beep[:100] = 0.5
    result = EchoEffect().apply(beep, {"delay_s": 0.2, "decay": 0.5, "sample_rate": SR})
    delay = int(0.2 * SR)
    assert np.allclose(result[delay:delay + 100], 0.25)


def test_echo_does_not_modify_original_and_stays_in_range(samples):
    original = samples.copy()
    result = EchoEffect().apply(samples, {"delay_s": 0.1, "decay": 1.0, "sample_rate": SR})
    assert np.array_equal(samples, original)
    assert np.abs(result).max() <= 1.0


def test_echo_invalid_inputs(samples):
    with pytest.raises(ValueError):
        EchoEffect().apply(samples, {"delay_s": 0})
    with pytest.raises(ValueError):
        EchoEffect().apply(samples, {"decay": 2})