package net.kyrangit.solaria.client.training;

import net.kyrangit.solaria.training.HostTrainingPoller;
import net.kyrangit.solaria.training.TrainingPackets;
import net.kyrangit.solaria.training.TrainingStatus;

/**
 * Client-side holder for the latest host-pushed training status, auto-hide timers,
 * and per-run user dismissal ({@code /solariatraining hide|show} or ScannerMenuScreen toggle).
 */
public final class ClientTrainingState {
	private static TrainingPackets.Status status = TrainingPackets.Status.HIDDEN;
	private static TrainingStatus.Mode lastTerminalMode;
	private static String lastTerminalRunId;
	private static long terminalAtNanos;
	private static String dismissedRunKey;
	private static boolean mutedWhileHidden;

	private ClientTrainingState() {
	}

	public static synchronized void update(TrainingPackets.Status next) {
		update(next, System.nanoTime());
	}

	public static synchronized void update(TrainingPackets.Status next, long nowNanos) {
		TrainingPackets.Status incoming = next == null ? TrainingPackets.Status.HIDDEN : next;
		TrainingStatus.Mode mode = incoming.parsedMode();
		if (mode == TrainingStatus.Mode.HIDDEN) {
			status = TrainingPackets.Status.HIDDEN;
			lastTerminalMode = null;
			lastTerminalRunId = null;
			terminalAtNanos = 0L;
			return;
		}
		if (mode == TrainingStatus.Mode.RUNNING) {
			status = incoming;
			lastTerminalMode = null;
			lastTerminalRunId = null;
			terminalAtNanos = 0L;
			return;
		}
		String runKey = activeKey(incoming);
		if (lastTerminalMode != mode || !runKey.equals(lastTerminalRunId)) {
			lastTerminalMode = mode;
			lastTerminalRunId = runKey;
			terminalAtNanos = nowNanos;
		}
		status = incoming;
	}

	public static synchronized void clear() {
		status = TrainingPackets.Status.HIDDEN;
		lastTerminalMode = null;
		lastTerminalRunId = null;
		terminalAtNanos = 0L;
		dismissedRunKey = null;
		mutedWhileHidden = false;
	}

	public static synchronized void hideHud() {
		if (status.parsedMode() == TrainingStatus.Mode.HIDDEN) {
			mutedWhileHidden = true;
		} else {
			dismissedRunKey = activeKey(status);
		}
	}

	public static synchronized void showHud() {
		dismissedRunKey = null;
		mutedWhileHidden = false;
	}

	public static synchronized void toggleHud() {
		if (isHudHidden()) {
			showHud();
		} else {
			hideHud();
		}
	}

	public static synchronized boolean isHudHidden() {
		if (mutedWhileHidden) {
			return true;
		}
		if (dismissedRunKey == null || status.parsedMode() == TrainingStatus.Mode.HIDDEN) {
			return false;
		}
		return dismissedRunKey.equals(activeKey(status));
	}

	/** Active or recently completed/stopped snapshot regardless of HUD mute state (for ScannerMenuScreen). */
	public static synchronized TrainingPackets.Status activeOrRecentStatus(long nowNanos) {
		TrainingStatus.Mode mode = status.parsedMode();
		if (mode == TrainingStatus.Mode.HIDDEN) {
			return TrainingPackets.Status.HIDDEN;
		}
		if (mode == TrainingStatus.Mode.COMPLETED || mode == TrainingStatus.Mode.FAILED) {
			long window = mode == TrainingStatus.Mode.COMPLETED
				? HostTrainingPoller.COMPLETED_WINDOW_NANOS
				: HostTrainingPoller.FAILED_WINDOW_NANOS;
			if ((nowNanos - terminalAtNanos) >= window) {
				return TrainingPackets.Status.HIDDEN;
			}
		}
		return status;
	}

	/** Snapshot eligible to draw on the in-game HUD overlay right now. */
	public static synchronized TrainingPackets.Status visibleHudStatus(long nowNanos) {
		TrainingPackets.Status active = activeOrRecentStatus(nowNanos);
		if (active.parsedMode() == TrainingStatus.Mode.HIDDEN || isHudHidden()) {
			return TrainingPackets.Status.HIDDEN;
		}
		return active;
	}

	private static String activeKey(TrainingPackets.Status s) {
		return s.runId().isEmpty() ? "__active__" : s.runId();
	}
}
