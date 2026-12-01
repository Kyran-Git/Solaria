package net.kyrangit.solaria.training;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import net.kyrangit.solaria.logging.ReasonCode;
import net.kyrangit.solaria.service.ServiceException;

import java.math.BigDecimal;
import java.util.Locale;

/**
 * Validated host-side snapshot of {@code GET /v1/training/status}.
 * Contains zero ML logic or credentials; unknown JSON fields are ignored.
 */
public record TrainingStatus(
	State state,
	String runId,
	String phase,
	int epoch,
	int totalEpochs,
	double progress,
	Double valAccuracy,
	boolean modelReady,
	String summary
) {
	public static final int MAX_EPOCHS = 1000;
	public static final int MAX_RUN_ID_LENGTH = 64;
	public static final int MAX_PHASE_LENGTH = 32;
	public static final int MAX_SUMMARY_LENGTH = 128;

	private static final TrainingStatus HIDDEN_STATUS = new TrainingStatus(
		State.IDLE, null, null, 0, 0, 0.0, null, false, null
	);

	public enum State {
		IDLE("idle"),
		RUNNING("running"),
		COMPLETED("completed"),
		FAILED("failed"),
		CANCELLED("cancelled");

		private final String wire;

		State(String wire) {
			this.wire = wire;
		}

		public String wire() {
			return wire;
		}

		public static State fromWire(String raw) throws ServiceException {
			if (raw == null) {
				throw protocol();
			}
			for (State value : values()) {
				if (value.wire.equals(raw)) {
					return value;
				}
			}
			throw protocol();
		}
	}

	public enum Mode {
		HIDDEN((byte) 0),
		RUNNING((byte) 1),
		COMPLETED((byte) 2),
		FAILED((byte) 3);

		private final byte wireValue;

		Mode(byte wireValue) {
			this.wireValue = wireValue;
		}

		public byte wireValue() {
			return wireValue;
		}

		public static Mode fromWireValue(byte value) {
			for (Mode mode : values()) {
				if (mode.wireValue == value) {
					return mode;
				}
			}
			return HIDDEN;
		}
	}

	public TrainingStatus {
		if (state == null) {
			throw new IllegalArgumentException("state must not be null");
		}
		if (runId != null && !runId.matches("[A-Za-z0-9_-]{1," + MAX_RUN_ID_LENGTH + "}")) {
			throw new IllegalArgumentException("invalid runId");
		}
		if (phase != null && !phase.matches("[a-z0-9_]{1," + MAX_PHASE_LENGTH + "}")) {
			throw new IllegalArgumentException("invalid phase");
		}
		if (epoch < 0 || epoch > MAX_EPOCHS || totalEpochs < 0 || totalEpochs > MAX_EPOCHS) {
			throw new IllegalArgumentException("epoch out of range");
		}
		if (!Double.isFinite(progress) || progress < 0.0 || progress > 1.0) {
			throw new IllegalArgumentException("progress out of range");
		}
		if (valAccuracy != null && (!Double.isFinite(valAccuracy) || valAccuracy < 0.0 || valAccuracy > 1.0)) {
			throw new IllegalArgumentException("valAccuracy out of range");
		}
		summary = sanitizeSummary(summary);
	}

	public static TrainingStatus hidden() {
		return HIDDEN_STATUS;
	}

	public Mode mode() {
		return switch (state) {
			case IDLE -> Mode.HIDDEN;
			case RUNNING -> Mode.RUNNING;
			case COMPLETED -> Mode.COMPLETED;
			case FAILED, CANCELLED -> Mode.FAILED;
		};
	}

	public int progressPercent() {
		return (int) Math.round(Math.max(0.0, Math.min(1.0, progress)) * 100.0);
	}

	public int accuracyPercent() {
		if (valAccuracy == null) {
			return -1;
		}
		return (int) Math.round(Math.max(0.0, Math.min(1.0, valAccuracy)) * 100.0);
	}

	public TrainingPackets.Status toPacket() {
		Mode m = mode();
		if (m == Mode.HIDDEN) {
			return TrainingPackets.Status.HIDDEN;
		}
		return new TrainingPackets.Status(
			m.wireValue(),
			runId == null ? "" : runId,
			phase == null ? "" : phase,
			epoch,
			totalEpochs,
			progressPercent(),
			accuracyPercent(),
			modelReady,
			summary == null ? "" : summary
		);
	}

	public static TrainingStatus fromJson(JsonObject object) throws ServiceException {
		if (object == null) {
			throw protocol();
		}
		require("api_v1".equals(requireText(object, "api_version")));
		State state = State.fromWire(requireText(object, "state"));
		String runId = optionalNullableText(object, "run_id", true);
		if (runId != null) {
			require(runId.matches("[A-Za-z0-9_-]{1," + MAX_RUN_ID_LENGTH + "}"));
		}
		String phase = optionalNullableText(object, "phase", true);
		if (phase != null) {
			require(phase.matches("[a-z0-9_]{1," + MAX_PHASE_LENGTH + "}"));
		}
		int epoch = requireInt(object, "epoch", 0, MAX_EPOCHS);
		int totalEpochs = requireInt(object, "total_epochs", 0, MAX_EPOCHS);
		double progress = requireDouble(object, "progress", 0.0, 1.0);
		Double valAccuracy = optionalNullableDouble(object, "val_accuracy", 0.0, 1.0);
		boolean modelReady = requireBoolean(object, "model_ready");
		String summary = optionalNullableText(object, "summary", false);
		return new TrainingStatus(state, runId, phase, epoch, totalEpochs, progress, valAccuracy, modelReady, summary);
	}

	public static String sanitizeSummary(String raw) {
		if (raw == null) {
			return null;
		}
		StringBuilder sb = new StringBuilder(Math.min(raw.length(), MAX_SUMMARY_LENGTH));
		boolean lastSpace = false;
		for (int i = 0; i < raw.length(); i++) {
			char c = raw.charAt(i);
			// Strip Minecraft section formatting codes and control chars so summaries stay plain text.
			if (c == '\u00A7') {
				if (i + 1 < raw.length()) {
					i++;
				}
				continue;
			}
			if (Character.isISOControl(c) || c == '\u200B') {
				if (!lastSpace && !sb.isEmpty()) {
					sb.append(' ');
					lastSpace = true;
				}
				continue;
			}
			sb.append(c);
			lastSpace = Character.isWhitespace(c);
			if (sb.length() >= MAX_SUMMARY_LENGTH) {
				break;
			}
		}
		String cleaned = sb.toString().strip();
		if (cleaned.length() > MAX_SUMMARY_LENGTH) {
			cleaned = cleaned.substring(0, MAX_SUMMARY_LENGTH);
		}
		return cleaned;
	}

	public static String plainPhaseLabelKey(String phase) {
		if (phase == null || phase.isBlank()) {
			return "solaria.training.phase.training";
		}
		return switch (phase.toLowerCase(Locale.ROOT)) {
			case "preparing" -> "solaria.training.phase.preparing";
			case "warmup" -> "solaria.training.phase.warmup";
			case "fine_tuning" -> "solaria.training.phase.fine_tuning";
			case "evaluating" -> "solaria.training.phase.evaluating";
			case "completed" -> "solaria.training.phase.completed";
			case "failed", "cancelled" -> "solaria.training.phase.stopped";
			default -> "solaria.training.phase.training";
		};
	}

	private static String requireText(JsonObject object, String key) throws ServiceException {
		require(object.has(key));
		JsonElement el = object.get(key);
		require(el.isJsonPrimitive() && el.getAsJsonPrimitive().isString());
		return el.getAsString();
	}

	private static String optionalNullableText(JsonObject object, String key, boolean requireKey) throws ServiceException {
		if (!object.has(key)) {
			require(!requireKey);
			return null;
		}
		JsonElement el = object.get(key);
		if (el.isJsonNull()) {
			return null;
		}
		require(el.isJsonPrimitive() && el.getAsJsonPrimitive().isString());
		return el.getAsString();
	}

	private static int requireInt(JsonObject object, String key, int min, int max) throws ServiceException {
		require(object.has(key));
		JsonElement el = object.get(key);
		require(el.isJsonPrimitive() && el.getAsJsonPrimitive().isNumber());
		try {
			int value = el.getAsBigDecimal().intValueExact();
			require(value >= min && value <= max);
			return value;
		} catch (ArithmeticException | NumberFormatException e) {
			throw protocol();
		}
	}

	private static double requireDouble(JsonObject object, String key, double min, double max) throws ServiceException {
		require(object.has(key));
		return parseDouble(object.get(key), min, max);
	}

	private static Double optionalNullableDouble(JsonObject object, String key, double min, double max) throws ServiceException {
		if (!object.has(key)) {
			return null;
		}
		JsonElement el = object.get(key);
		if (el.isJsonNull()) {
			return null;
		}
		return parseDouble(el, min, max);
	}

	private static double parseDouble(JsonElement el, double min, double max) throws ServiceException {
		require(el.isJsonPrimitive() && el.getAsJsonPrimitive().isNumber());
		double value;
		try {
			BigDecimal bd = el.getAsBigDecimal();
			value = bd.doubleValue();
		} catch (NumberFormatException e) {
			throw protocol();
		}
		require(Double.isFinite(value) && value >= min && value <= max);
		return value;
	}

	private static boolean requireBoolean(JsonObject object, String key) throws ServiceException {
		require(object.has(key));
		JsonElement el = object.get(key);
		require(el.isJsonPrimitive() && el.getAsJsonPrimitive().isBoolean());
		return el.getAsBoolean();
	}

	private static void require(boolean condition) throws ServiceException {
		if (!condition) {
			throw protocol();
		}
	}

	private static ServiceException protocol() {
		return new ServiceException(ReasonCode.SERVICE_PROTOCOL_ERROR);
	}
}
