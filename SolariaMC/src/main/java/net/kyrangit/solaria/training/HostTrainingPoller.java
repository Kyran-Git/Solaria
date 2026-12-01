package net.kyrangit.solaria.training;

import net.fabricmc.fabric.api.event.lifecycle.v1.ServerLifecycleEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerTickEvents;
import net.fabricmc.fabric.api.networking.v1.ServerPlayConnectionEvents;
import net.fabricmc.fabric.api.networking.v1.ServerPlayNetworking;
import net.kyrangit.solaria.config.ConfigManager;
import net.kyrangit.solaria.config.SolariaConfig;
import net.kyrangit.solaria.logging.PrivacyLog;
import net.kyrangit.solaria.logging.ReasonCode;
import net.kyrangit.solaria.service.AiServiceClient;
import net.kyrangit.solaria.service.ServiceException;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerPlayer;

import java.util.Objects;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.Future;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Host-only asynchronous poller for {@code GET /v1/training/status}.
 * Never runs HTTP on the server tick thread, never logs tokens/URLs, and never spams logs or students.
 */
public final class HostTrainingPoller {
	public static final long POLL_RUNNING_NANOS = 2_000_000_000L;
	public static final long POLL_IDLE_NANOS = 5_000_000_000L;
	public static final long POLL_OFFLINE_NANOS = 15_000_000_000L;
	public static final long COMPLETED_WINDOW_NANOS = 25_000_000_000L;
	public static final long FAILED_WINDOW_NANOS = 10_000_000_000L;

	private final ConfigManager config;
	private final Tracker tracker = new Tracker();
	private final AtomicBoolean polling = new AtomicBoolean(false);
	private ThreadPoolExecutor workers;
	private Future<?> activePoll;
	private volatile boolean stopped;

	public HostTrainingPoller(ConfigManager config) {
		this.config = config;
	}

	public void install() {
		ServerLifecycleEvents.SERVER_STARTING.register(server -> {
			stopped = false;
			tracker.reset();
			polling.set(false);
		});
		ServerPlayConnectionEvents.JOIN.register((handler, sender, server) -> {
			tracker.expireIfNeeded(System.nanoTime());
			ServerPlayNetworking.send(handler.getPlayer(), tracker.currentVisible());
		});
		ServerTickEvents.END_SERVER_TICK.register(this::onTick);
		ServerLifecycleEvents.SERVER_STOPPING.register(server -> stop());
	}

	private void onTick(MinecraftServer server) {
		if (stopped) {
			return;
		}
		long now = System.nanoTime();
		if (tracker.expireIfNeeded(now)) {
			broadcastIfChanged(server);
		}
		if (polling.get() || !tracker.shouldPoll(now)) {
			return;
		}
		if (!polling.compareAndSet(false, true)) {
			return;
		}
		SolariaConfig policy = config.current();
		try {
			activePoll = ensureWorkers().submit(() -> {
				TrainingStatus status = null;
				ReasonCode failure = null;
				try (AiServiceClient client = AiServiceClient.fromEnvironment(policy)) {
					status = client.trainingStatus();
				} catch (ServiceException e) {
					failure = e.reasonCode();
				} catch (RuntimeException e) {
					failure = ReasonCode.SERVICE_UNAVAILABLE;
				}
				TrainingStatus parsed = status;
				ReasonCode error = failure;
				try {
					server.execute(() -> applyResult(server, parsed, error));
				} catch (RejectedExecutionException ignored) {
					polling.set(false);
				}
			});
		} catch (RejectedExecutionException ignored) {
			polling.set(false);
		}
	}

	private void applyResult(MinecraftServer server, TrainingStatus parsed, ReasonCode error) {
		polling.set(false);
		if (stopped) {
			return;
		}
		long now = System.nanoTime();
		if (parsed != null) {
			tracker.onSuccess(parsed, now);
		} else {
			ReasonCode toLog = tracker.onFailure(error == null ? ReasonCode.SERVICE_UNAVAILABLE : error, now);
			if (toLog != null) {
				PrivacyLog.failure(toLog);
			}
		}
		broadcastIfChanged(server);
	}

	private void broadcastIfChanged(MinecraftServer server) {
		TrainingPackets.Status packet = tracker.consumeBroadcastIfChanged();
		if (packet == null) {
			return;
		}
		for (ServerPlayer player : server.getPlayerList().getPlayers()) {
			ServerPlayNetworking.send(player, packet);
		}
	}

	private ThreadPoolExecutor ensureWorkers() {
		if (workers == null) {
			workers = new ThreadPoolExecutor(
				1,
				1,
				0L,
				TimeUnit.MILLISECONDS,
				new ArrayBlockingQueue<>(1),
				runnable -> {
					Thread t = new Thread(runnable, "solaria-training-poller");
					t.setDaemon(true);
					return t;
				},
				new ThreadPoolExecutor.DiscardPolicy()
			);
		}
		return workers;
	}

	private void stop() {
		stopped = true;
		if (activePoll != null) {
			activePoll.cancel(true);
			activePoll = null;
		}
		if (workers != null) {
			workers.shutdownNow();
			workers = null;
		}
		polling.set(false);
		tracker.reset();
	}

	/**
	 * Deterministic, Minecraft-free state tracker for adaptive cadence, post-run summary windows,
	 * online->offline failure logging, and quantized packet deduplication.
	 */
	public static final class Tracker {
		private TrainingPackets.Status currentVisible = TrainingPackets.Status.HIDDEN;
		private TrainingPackets.Status lastBroadcast = TrainingPackets.Status.HIDDEN;
		private boolean serviceOnline;
		private long nextPollNanos;
		private TrainingStatus.Mode lastTerminalMode;
		private String lastTerminalRunId;
		private long terminalObservedAtNanos;

		public boolean shouldPoll(long nowNanos) {
			return nowNanos >= nextPollNanos;
		}

		public long nextPollNanos() {
			return nextPollNanos;
		}

		public boolean isServiceOnline() {
			return serviceOnline;
		}

		public TrainingPackets.Status currentVisible() {
			return currentVisible;
		}

		public TrainingPackets.Status onSuccess(TrainingStatus status, long nowNanos) {
			Objects.requireNonNull(status, "status");
			serviceOnline = true;
			TrainingStatus.Mode mode = status.mode();
			if (mode == TrainingStatus.Mode.RUNNING) {
				clearTerminal();
				currentVisible = status.toPacket();
				nextPollNanos = nowNanos + POLL_RUNNING_NANOS;
			} else if (mode == TrainingStatus.Mode.COMPLETED || mode == TrainingStatus.Mode.FAILED) {
				String runKey = status.runId() == null ? "" : status.runId();
				if (lastTerminalMode != mode || !runKey.equals(lastTerminalRunId)) {
					lastTerminalMode = mode;
					lastTerminalRunId = runKey;
					terminalObservedAtNanos = nowNanos;
				}
				long window = mode == TrainingStatus.Mode.COMPLETED ? COMPLETED_WINDOW_NANOS : FAILED_WINDOW_NANOS;
				currentVisible = (nowNanos - terminalObservedAtNanos) < window
					? status.toPacket()
					: TrainingPackets.Status.HIDDEN;
				nextPollNanos = nowNanos + POLL_IDLE_NANOS;
			} else {
				clearTerminal();
				currentVisible = TrainingPackets.Status.HIDDEN;
				nextPollNanos = nowNanos + POLL_IDLE_NANOS;
			}
			return currentVisible;
		}

		/** Returns a reason code to log only on an online -> offline transition; null otherwise. */
		public ReasonCode onFailure(ReasonCode reason, long nowNanos) {
			ReasonCode toLog = serviceOnline ? (reason == null ? ReasonCode.SERVICE_UNAVAILABLE : reason) : null;
			serviceOnline = false;
			clearTerminal();
			currentVisible = TrainingPackets.Status.HIDDEN;
			nextPollNanos = nowNanos + POLL_OFFLINE_NANOS;
			return toLog;
		}

		public boolean expireIfNeeded(long nowNanos) {
			if (lastTerminalMode == null || currentVisible.parsedMode() == TrainingStatus.Mode.HIDDEN) {
				return false;
			}
			long window = lastTerminalMode == TrainingStatus.Mode.COMPLETED
				? COMPLETED_WINDOW_NANOS
				: FAILED_WINDOW_NANOS;
			if ((nowNanos - terminalObservedAtNanos) >= window) {
				currentVisible = TrainingPackets.Status.HIDDEN;
				return true;
			}
			return false;
		}

		public TrainingPackets.Status consumeBroadcastIfChanged() {
			if (!currentVisible.equals(lastBroadcast)) {
				lastBroadcast = currentVisible;
				return currentVisible;
			}
			return null;
		}

		public void reset() {
			currentVisible = TrainingPackets.Status.HIDDEN;
			lastBroadcast = TrainingPackets.Status.HIDDEN;
			serviceOnline = false;
			nextPollNanos = 0L;
			clearTerminal();
		}

		private void clearTerminal() {
			lastTerminalMode = null;
			lastTerminalRunId = null;
			terminalObservedAtNanos = 0L;
		}
	}
}
