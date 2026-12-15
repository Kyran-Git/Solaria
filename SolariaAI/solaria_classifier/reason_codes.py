"""Shared plain-language catalogue of wire reason codes across Solaria."""

from __future__ import annotations

REASON_CODE_CATALOGUE: dict[str, dict[str, str]] = {
    "CONF_BELOW_THRESHOLD": {
        "code": "CONF_BELOW_THRESHOLD",
        "audience": "both",
        "teacher_message": (
            "The AI was not sure enough which Solar System body this drawing shows."
        ),
        "student_message": (
            "The AI is not sure which body you drew. Ask your teacher to check it."
        ),
        "action": (
            "Pick the right Solar System body in Student Scans or ask the student to scan again."
        ),
    },
    "no_drawing_found": {
        "code": "no_drawing_found",
        "audience": "both",
        "teacher_message": "No drawing was detected on the page in this photo.",
        "student_message": "We could not see a drawing on the page.",
        "action": "Place a clear drawing on light paper in view and scan again.",
    },
    "too_blurry": {
        "code": "too_blurry",
        "audience": "both",
        "teacher_message": "The photo was too blurry for the AI to read.",
        "student_message": "The photo looks blurry.",
        "action": "Hold the page and camera steady, wait for focus, and scan again.",
    },
    "too_dark": {
        "code": "too_dark",
        "audience": "both",
        "teacher_message": "The photo was too dark to see the drawing clearly.",
        "student_message": "The photo is too dark.",
        "action": "Move into brighter light and take the photo again.",
    },
    "too_bright": {
        "code": "too_bright",
        "audience": "both",
        "teacher_message": "Glare washed out the page in this photo.",
        "student_message": "The photo is too bright or has glare.",
        "action": "Tilt the page away from direct light and scan again.",
    },
    "low_contrast": {
        "code": "low_contrast",
        "audience": "both",
        "teacher_message": "The drawing lines were too faint against the paper.",
        "student_message": "Your drawing lines are too light to see.",
        "action": "Draw darker lines on plain light paper and scan again.",
    },
    "drawing_too_small": {
        "code": "drawing_too_small",
        "audience": "both",
        "teacher_message": "The drawing filled too little of the camera frame.",
        "student_message": "Your drawing looks too small in the camera.",
        "action": "Hold the drawing closer so it fills most of the frame and scan again.",
    },
    "drawing_off_centre": {
        "code": "drawing_off_centre",
        "audience": "both",
        "teacher_message": "The drawing was too close to the edge of the frame.",
        "student_message": "Your drawing is too close to the edge.",
        "action": "Center the drawing inside the camera box and scan again.",
    },
    "QUALITY_REJECTED": {
        "code": "QUALITY_REJECTED",
        "audience": "both",
        "teacher_message": "This scan did not pass the photo clarity check or was sent back.",
        "student_message": "Please retake your photo so your drawing is clear.",
        "action": "Ask the student to retake a bright, steady, centered photo.",
    },
    "REVIEW_CONFLICT": {
        "code": "REVIEW_CONFLICT",
        "audience": "teacher",
        "teacher_message": "This scan changed while you were reviewing it.",
        "student_message": "Waiting for the teacher to finish checking your scan.",
        "action": "Refresh the scan list and open the scan again before saving.",
    },
    "NOT_FOUND": {
        "code": "NOT_FOUND",
        "audience": "both",
        "teacher_message": (
            "That scan or training run is no longer in memory (expired or cleared on restart)."
        ),
        "student_message": "Your scan expired before it was finished.",
        "action": "Ask the student to submit a fresh scan.",
    },
    "UNAUTHORIZED": {
        "code": "UNAUTHORIZED",
        "audience": "teacher",
        "teacher_message": "The startup password did not match the running SolariaAI service.",
        "student_message": "The teacher host needs to reconnect to SolariaAI.",
        "action": "Paste the current startup password and click Connect again.",
    },
    "SERVICE_TOKEN_MISSING": {
        "code": "SERVICE_TOKEN_MISSING",
        "audience": "teacher",
        "teacher_message": "Minecraft started without the SolariaAI startup password file.",
        "student_message": "The scanner is not connected yet. Tell your teacher.",
        "action": "Start Solaria using Start-Solaria.cmd so Minecraft gets the password.",
    },
    "SERVICE_UNAVAILABLE": {
        "code": "SERVICE_UNAVAILABLE",
        "audience": "both",
        "teacher_message": "SolariaAI is not reachable or is shutting down.",
        "student_message": "The AI service is offline. Ask your teacher.",
        "action": "Check that the SolariaAI window is still running on the teacher PC.",
    },
    "MODEL_UNAVAILABLE": {
        "code": "MODEL_UNAVAILABLE",
        "audience": "both",
        "teacher_message": "No AI model is loaded for live scanning right now.",
        "student_message": "The AI scanner is not ready yet. Ask your teacher.",
        "action": "Start SolariaAI in Demo mode or with a trained model.onnx file.",
    },
    "QUEUE_FULL": {
        "code": "QUEUE_FULL",
        "audience": "both",
        "teacher_message": "Too many drawings arrived at the exact same moment.",
        "student_message": "The scanner is busy right now.",
        "action": "Wait a few seconds and submit the drawing again.",
    },
    "SCAN_TIMEOUT": {
        "code": "SCAN_TIMEOUT",
        "audience": "both",
        "teacher_message": "The scan took too long to finish.",
        "student_message": "The scan timed out.",
        "action": "Check the teacher PC is not busy and try scanning again.",
    },
    "INPUT_INVALID": {
        "code": "INPUT_INVALID",
        "audience": "teacher",
        "teacher_message": "The request contained an unsupported image or invalid setting.",
        "student_message": "That scan could not be read.",
        "action": "Check the entered setting or send a PNG or JPEG photo within the size limit.",
    },
    "INTERNAL_ERROR": {
        "code": "INTERNAL_ERROR",
        "audience": "teacher",
        "teacher_message": "SolariaAI hit an unexpected internal error.",
        "student_message": "Something went wrong while checking your drawing.",
        "action": "Retry once. If it repeats, check Under the hood diagnostics or restart.",
    },
    "TRAINING_UNAVAILABLE": {
        "code": "TRAINING_UNAVAILABLE",
        "audience": "teacher",
        "teacher_message": (
            "Real AI training or export is unavailable right now (locked during active scans, "
            "missing dataset, or missing PyTorch/ONNX packages)."
        ),
        "student_message": "Model training is not available right now.",
        "action": (
            "Wait until class scans finish, use Demo mode, or check your local Python setup."
        ),
    },
    "TRAINING_ACTIVE": {
        "code": "TRAINING_ACTIVE",
        "audience": "teacher",
        "teacher_message": "A training run is already in progress.",
        "student_message": "AI training is currently running.",
        "action": "Wait for the current run to finish or click Stop training first.",
    },
    "TRAINING_NOT_ACTIVE": {
        "code": "TRAINING_NOT_ACTIVE",
        "audience": "teacher",
        "teacher_message": "No training run is currently running to stop.",
        "student_message": "No AI training is running right now.",
        "action": "No action needed. Start a new run when ready.",
    },
}


def describe_reason_code(code: str) -> dict[str, str] | None:
    """Return a copy of the catalogue entry for a wire reason code, or None."""
    entry = REASON_CODE_CATALOGUE.get(code)
    return dict(entry) if entry is not None else None
