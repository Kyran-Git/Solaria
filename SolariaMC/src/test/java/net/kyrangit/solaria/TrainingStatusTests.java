package net.kyrangit.solaria;

import com.sun.net.httpserver.HttpServer;
import io.netty.buffer.Unpooled;
import net.kyrangit.solaria.client.training.ClientTrainingState;
import net.kyrangit.solaria.config.ConfigCodec;
import net.kyrangit.solaria.config.SolariaConfig;
import net.kyrangit.solaria.logging.ReasonCode;
import net.kyrangit.solaria.service.AiServiceClient;
import net.kyrangit.solaria.service.RuntimeResponses;
import net.kyrangit.solaria.service.ServiceException;
import net.kyrangit.solaria.training.HostTrainingPoller;
import net.kyrangit.solaria.training.TrainingPackets;
import net.kyrangit.solaria.training.TrainingStatus;
import net.minecraft.core.RegistryAccess;
import net.minecraft.network.RegistryFriendlyByteBuf;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

/** Dependency-free unit and loopback HTTP fixture tests for host/client training status sync. */
public final class TrainingStatusTests {
	private static final String TOKEN = "synthetic-training-token";
	private static int assertions;

	public static void main(String[] args) throws Exception {
		parsingAndSanitization();
		packetCodecAndLangKeys();
		loopbackHttpFixtures();
		pollerTrackerCadenceAndWindowing();
		clientTrainingStateLifecycle();
		System.out.println("Training status (synthetic): " + assertions + " assertions passed.");
	}

	private static void packetCodecAndLangKeys() throws Exception {
		TrainingPackets.Status original = new TrainingPackets.Status(
			TrainingStatus.Mode.RUNNING.wireValue(),
			"20261201T101500Z_abc123",
			"fine_tuning",
			4,
			10,
			40,
			86,
			false,
			"Fine-tuning planet details"
		);
		RegistryFriendlyByteBuf buf = new RegistryFriendlyByteBuf(Unpooled.buffer(), RegistryAccess.EMPTY);
		try {
			TrainingPackets.Status.CODEC.encode(buf, original);
			TrainingPackets.Status decoded = TrainingPackets.Status.CODEC.decode(buf);
			check(decoded.equals(original), "TrainingPackets.Status CODEC round-trips cleanly");
		} finally {
			buf.release();
		}

		// Out-of-range fields clamp safely on packet construction
		TrainingPackets.Status clamped = new TrainingPackets.Status(
			(byte) 99, "r".repeat(100), "p".repeat(64), 9999, -5, 150, 120, true, "\u00a7cTest\nline"
		);
		check(clamped.parsedMode() == TrainingStatus.Mode.HIDDEN, "Invalid mode clamps to HIDDEN");
		check(clamped.runId().length() == TrainingStatus.MAX_RUN_ID_LENGTH, "RunId clipped");
		check(clamped.phase().length() == TrainingStatus.MAX_PHASE_LENGTH, "Phase clipped");
		check(clamped.epoch() == TrainingStatus.MAX_EPOCHS && clamped.totalEpochs() == 0, "Epochs clamped");
		check(clamped.progressPercent() == 100 && clamped.accuracyPercent() == 100, "Percents clamped");
		check("Test line".equals(clamped.summary()), "Packet summary sanitized");

		check("solaria.training.phase.warmup".equals(TrainingStatus.plainPhaseLabelKey("warmup")), "Warmup phase key");
		check("solaria.training.phase.fine_tuning".equals(TrainingStatus.plainPhaseLabelKey("fine_tuning")),
			"Fine-tuning phase key");
		check("solaria.training.phase.preparing".equals(TrainingStatus.plainPhaseLabelKey("preparing")),
			"Preparing phase key");

		Path langPath = Path.of("src/main/resources/assets/solariamod/lang/en_us.json");
		if (!Files.exists(langPath)) {
			langPath = Path.of("SolariaMC/src/main/resources/assets/solariamod/lang/en_us.json");
		}
		var lang = RuntimeResponses.parse(Files.readString(langPath));
		for (String key : new String[]{
			"solaria.training.hud.running",
			"solaria.training.hud.completed",
			"solaria.training.hud.completed_demo",
			"solaria.training.hud.failed",
			"solaria.training.phase.preparing",
			"solaria.training.phase.warmup",
			"solaria.training.phase.fine_tuning",
			"solaria.training.command.hidden",
			"solaria.training.command.shown",
			"solaria.training.menu.completed",
			"solaria.training.menu.completed_demo",
			"solaria.training.menu.hide_hud",
			"solaria.training.menu.show_hud"
		}) {
			check(lang.has(key), "Translation key present: " + key);
		}
	}

	private static void parsingAndSanitization() throws Exception {
		TrainingStatus idle = TrainingStatus.fromJson(RuntimeResponses.parse("""
			{"api_version":"api_v1","state":"idle","run_id":null,"phase":null,
			"epoch":0,"total_epochs":0,"progress":0.0,"val_accuracy":null,
			"model_ready":false,"summary":null,"extra_future_field":"ignored"}
			"""));
		check(idle.state() == TrainingStatus.State.IDLE, "Idle state parsed");
		check(idle.mode() == TrainingStatus.Mode.HIDDEN, "Idle resolves to HIDDEN mode");
		check(idle.accuracyPercent() == -1, "Null val_accuracy maps to -1");
		check(idle.toPacket().equals(TrainingPackets.Status.HIDDEN), "Idle maps to HIDDEN packet");

		TrainingStatus running = TrainingStatus.fromJson(RuntimeResponses.parse("""
			{"api_version":"api_v1","state":"running","run_id":"20261201T101500Z_abc123",
			"phase":"fine_tuning","epoch":4,"total_epochs":10,"progress":0.40,
			"val_accuracy":0.864,"model_ready":true,"summary":"\u00a7bFine-tuning\\nplanet details\\t(Epoch 4)"}
			"""));
		check(running.mode() == TrainingStatus.Mode.RUNNING, "Running mode");
		check(running.progressPercent() == 40, "Progress quantized to 40%");
		check(running.accuracyPercent() == 86, "Accuracy quantized to 86%");
		check("Fine-tuning planet details (Epoch 4)".equals(running.summary()), "Summary sanitized to plain text");
		check(!running.summary().contains("\u00a7"), "Section codes stripped from summary");

		String longSummary = "a".repeat(200);
		TrainingStatus clipped = TrainingStatus.fromJson(RuntimeResponses.parse("""
			{"api_version":"api_v1","state":"completed","run_id":"run_2","phase":"completed",
			"epoch":10,"total_epochs":10,"progress":1.0,"val_accuracy":0.92,
			"model_ready":true,"summary":"%s"}
			""".formatted(longSummary)));
		check(clipped.summary().length() == TrainingStatus.MAX_SUMMARY_LENGTH, "Summary clipped to 128 chars");
		check(clipped.mode() == TrainingStatus.Mode.COMPLETED, "Completed mode");

		TrainingStatus cancelled = TrainingStatus.fromJson(RuntimeResponses.parse("""
			{"api_version":"api_v1","state":"cancelled","run_id":"run_3","phase":"cancelled",
			"epoch":2,"total_epochs":10,"progress":0.2,"val_accuracy":null,"model_ready":false}
			"""));
		check(cancelled.mode() == TrainingStatus.Mode.FAILED, "Cancelled maps to FAILED mode");

		String base = """
			{"api_version":"api_v1","state":"running","run_id":"run_1","phase":"warmup",
			"epoch":1,"total_epochs":5,"progress":0.2,"val_accuracy":0.5,"model_ready":false,"summary":"ok"}
			""";
		for (String bad : new String[]{
			base.replace("\"api_v1\"", "\"api_v2\""),
			base.replace("\"running\"", "\"queued\""),
			base.replace("\"run_1\"", "\"bad/run\""),
			base.replace("\"warmup\"", "\"WarmUp\""),
			base.replace("\"epoch\":1", "\"epoch\":-1"),
			base.replace("\"epoch\":1", "\"epoch\":1001"),
			base.replace("\"epoch\":1", "\"epoch\":1.5"),
			base.replace("\"progress\":0.2", "\"progress\":1.2"),
			base.replace("\"val_accuracy\":0.5", "\"val_accuracy\":-0.01"),
			base.replace("\"model_ready\":false", "\"model_ready\":\"false\"")
		}) {
			expectProtocolError(() -> TrainingStatus.fromJson(RuntimeResponses.parse(bad)));
		}
	}

	private static void loopbackHttpFixtures() throws Exception {
		AtomicReference<String> body = new AtomicReference<>("""
			{"api_version":"api_v1","state":"idle","run_id":null,"phase":null,
			"epoch":0,"total_epochs":0,"progress":0.0,"val_accuracy":null,"model_ready":false,"summary":null}
			""");
		AtomicInteger status = new AtomicInteger(200);
		AtomicInteger delay = new AtomicInteger(0);
		AtomicReference<String> contentType = new AtomicReference<>("application/json");
		AtomicReference<String> authSeen = new AtomicReference<>();
		AtomicReference<String> acceptSeen = new AtomicReference<>();
		AtomicReference<String> pathSeen = new AtomicReference<>();

		HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
		var workers = Executors.newVirtualThreadPerTaskExecutor();
		server.setExecutor(workers);
		server.createContext("/", exchange -> {
			try (exchange) {
				pathSeen.set(exchange.getRequestURI().getPath());
				authSeen.set(exchange.getRequestHeaders().getFirst("Authorization"));
				acceptSeen.set(exchange.getRequestHeaders().getFirst("Accept"));
				exchange.getResponseHeaders().set("Content-Type", contentType.get());
				byte[] bytes = body.get().getBytes(StandardCharsets.UTF_8);
				exchange.sendResponseHeaders(status.get(), bytes.length);
				if (delay.get() > 0) {
					Thread.sleep(delay.get());
				}
				exchange.getResponseBody().write(bytes);
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
			} catch (java.io.IOException ignored) {
			}
		});
		server.start();
		SolariaConfig config = ConfigCodec.parse(
			"{\"service_url\":\"http://127.0.0.1:" + server.getAddress().getPort()
				+ "\",\"connect_timeout_ms\":200,\"request_timeout_ms\":800}"
		);
		try (AiServiceClient client = new AiServiceClient(config, TOKEN)) {
			TrainingStatus idle = client.trainingStatus();
			check(idle.state() == TrainingStatus.State.IDLE, "HTTP idle response parsed");
			check("/v1/training/status".equals(pathSeen.get()), "Endpoint path is /v1/training/status");
			check(("Bearer " + TOKEN).equals(authSeen.get()), "Authorization header sent");
			check("application/json".equals(acceptSeen.get()), "Accept header sent");

			body.set("""
				{"api_version":"api_v1","state":"running","run_id":"r1","phase":"warmup",
				"epoch":2,"total_epochs":8,"progress":0.25,"val_accuracy":0.74,"model_ready":false,
				"summary":"Warming up classifier"}
				""");
			TrainingStatus running = client.trainingStatus();
			check(running.state() == TrainingStatus.State.RUNNING && running.epoch() == 2 && running.totalEpochs() == 8,
				"HTTP running response parsed");

			body.set("""
				{"api_version":"api_v1","state":"completed","run_id":"r1","phase":"completed",
				"epoch":8,"total_epochs":8,"progress":1.0,"val_accuracy":0.91,"model_ready":true,
				"summary":"New AI ready"}
				""");
			TrainingStatus completed = client.trainingStatus();
			check(completed.state() == TrainingStatus.State.COMPLETED && completed.modelReady()
				&& completed.accuracyPercent() == 91, "HTTP completed response parsed");

			// Older SolariaAI returning JSON 404 NOT_FOUND
			status.set(404);
			body.set("{\"api_version\":\"api_v1\",\"reason_code\":\"NOT_FOUND\",\"message\":\"missing\"}");
			expectReason(ReasonCode.NOT_FOUND, client::trainingStatus);

			// Older server returning bare text/html 404
			contentType.set("text/html");
			body.set("404 Not Found");
			expectReason(ReasonCode.SERVICE_PROTOCOL_ERROR, client::trainingStatus);

			// Oversized payload rejected
			status.set(200);
			contentType.set("application/json");
			body.set(" ".repeat(AiServiceClient.MAX_RESPONSE_BYTES + 1));
			expectReason(ReasonCode.SERVICE_PROTOCOL_ERROR, client::trainingStatus);

			// Timeout bounded
			body.set("""
				{"api_version":"api_v1","state":"idle","run_id":null,"phase":null,
				"epoch":0,"total_epochs":0,"progress":0.0,"val_accuracy":null,"model_ready":false}
				""");
			delay.set(1200);
			expectReason(ReasonCode.SCAN_TIMEOUT, client::trainingStatus);
			delay.set(0);
		} finally {
			server.stop(0);
			workers.shutdownNow();
		}

		try (AiServiceClient offline = new AiServiceClient(config, TOKEN)) {
			expectReason(ReasonCode.SERVICE_UNAVAILABLE, offline::trainingStatus);
		}
	}

	private static void pollerTrackerCadenceAndWindowing() {
		HostTrainingPoller.Tracker tracker = new HostTrainingPoller.Tracker();
		long t = 1_000_000_000L;

		// Failure while already offline should NOT return a reason code to log (no startup spam).
		check(tracker.onFailure(ReasonCode.NOT_FOUND, t) == null, "Initial offline failure does not log");
		check(tracker.nextPollNanos() == t + HostTrainingPoller.POLL_OFFLINE_NANOS, "Offline backoff is 15s");
		check(tracker.currentVisible().equals(TrainingPackets.Status.HIDDEN), "Offline resolves to HIDDEN");
		check(tracker.consumeBroadcastIfChanged() == null, "No broadcast when already HIDDEN");

		// Recover with RUNNING -> 2s cadence + broadcast.
		t += 15_000_000_000L;
		TrainingStatus run1 = new TrainingStatus(
			TrainingStatus.State.RUNNING, "run_10", "warmup", 1, 5, 0.20, null, false, "Warming up"
		);
		tracker.onSuccess(run1, t);
		check(tracker.isServiceOnline(), "Service marked online");
		check(tracker.nextPollNanos() == t + HostTrainingPoller.POLL_RUNNING_NANOS, "Running cadence is 2s");
		TrainingPackets.Status pkt1 = tracker.consumeBroadcastIfChanged();
		check(pkt1 != null && pkt1.parsedMode() == TrainingStatus.Mode.RUNNING && pkt1.epoch() == 1,
			"Running snapshot broadcast");
		// Identical quantized snapshot should not re-broadcast.
		tracker.onSuccess(run1, t + 2_000_000_000L);
		check(tracker.consumeBroadcastIfChanged() == null, "Identical snapshot deduplicated");

		// Transition to COMPLETED -> 25s summary window + 5s cadence.
		t += 5_000_000_000L;
		TrainingStatus done1 = new TrainingStatus(
			TrainingStatus.State.COMPLETED, "run_10", "completed", 5, 5, 1.0, 0.92, true, "Done"
		);
		tracker.onSuccess(done1, t);
		check(tracker.nextPollNanos() == t + HostTrainingPoller.POLL_IDLE_NANOS, "Completed cadence is 5s");
		TrainingPackets.Status pktDone = tracker.consumeBroadcastIfChanged();
		check(pktDone != null && pktDone.parsedMode() == TrainingStatus.Mode.COMPLETED && pktDone.accuracyPercent() == 92,
			"Completed snapshot broadcast");
		check(!tracker.expireIfNeeded(t + 24_000_000_000L), "Still visible at 24s");
		check(tracker.expireIfNeeded(t + 25_000_000_000L), "Expires at 25s");
		check(tracker.currentVisible().equals(TrainingPackets.Status.HIDDEN), "Expired snapshot becomes HIDDEN");
		TrainingPackets.Status pktHide = tracker.consumeBroadcastIfChanged();
		check(pktHide != null && pktHide.equals(TrainingPackets.Status.HIDDEN), "Expiration broadcasts HIDDEN");

		// Polling the same completed run_id after 25s must NOT re-open the banner.
		tracker.onSuccess(done1, t + 30_000_000_000L);
		check(tracker.currentVisible().equals(TrainingPackets.Status.HIDDEN), "Same completed run stays hidden");
		check(tracker.consumeBroadcastIfChanged() == null, "No re-broadcast for expired run");

		// A new failed run_id opens a 10s window, and online->offline logs once.
		t += 35_000_000_000L;
		TrainingStatus fail2 = new TrainingStatus(
			TrainingStatus.State.FAILED, "run_11", "failed", 2, 5, 0.4, null, false, "Stopped"
		);
		tracker.onSuccess(fail2, t);
		check(tracker.currentVisible().parsedMode() == TrainingStatus.Mode.FAILED, "New failed run visible");
		check(!tracker.expireIfNeeded(t + 9_000_000_000L), "Failed still visible at 9s");
		check(tracker.expireIfNeeded(t + 10_000_000_000L), "Failed expires at 10s");

		ReasonCode firstDrop = tracker.onFailure(ReasonCode.SERVICE_UNAVAILABLE, t + 11_000_000_000L);
		check(firstDrop == ReasonCode.SERVICE_UNAVAILABLE, "Online -> offline logs once");
		ReasonCode secondDrop = tracker.onFailure(ReasonCode.SERVICE_UNAVAILABLE, t + 26_000_000_000L);
		check(secondDrop == null, "Repeated offline poll does not log");
	}

	private static void clientTrainingStateLifecycle() {
		ClientTrainingState.clear();
		long t = 10_000_000_000L;

		TrainingPackets.Status running = new TrainingPackets.Status(
			TrainingStatus.Mode.RUNNING.wireValue(), "run_a", "fine_tuning", 3, 10, 30, 81, false, "Fine-tuning"
		);
		ClientTrainingState.update(running, t);
		check(ClientTrainingState.visibleHudStatus(t).equals(running), "HUD shows active running status");

		// Hide HUD for active run_a; menu status remains visible while HUD suppresses it.
		ClientTrainingState.hideHud();
		check(ClientTrainingState.visibleHudStatus(t).equals(TrainingPackets.Status.HIDDEN), "HUD hidden after dismiss");
		check(ClientTrainingState.activeOrRecentStatus(t).equals(running), "Scanner menu still sees active training");

		// New run_id re-enables HUD visibility.
		TrainingPackets.Status runB = new TrainingPackets.Status(
			TrainingStatus.Mode.RUNNING.wireValue(), "run_b", "warmup", 1, 5, 20, -1, false, "Warming up"
		);
		ClientTrainingState.update(runB, t + 1_000_000_000L);
		check(ClientTrainingState.visibleHudStatus(t + 1_000_000_000L).equals(runB), "New run_id re-shows HUD");

		// Completed auto-hides after 25s.
		TrainingPackets.Status doneB = new TrainingPackets.Status(
			TrainingStatus.Mode.COMPLETED.wireValue(), "run_b", "completed", 5, 5, 100, 94, true, "Ready"
		);
		long doneAt = t + 2_000_000_000L;
		ClientTrainingState.update(doneB, doneAt);
		check(ClientTrainingState.visibleHudStatus(doneAt + 24_000_000_000L).equals(doneB), "Completed visible at 24s");
		check(ClientTrainingState.visibleHudStatus(doneAt + 25_000_000_000L).equals(TrainingPackets.Status.HIDDEN),
			"Completed auto-hides at 25s");

		// Disconnect cleanup clears everything.
		ClientTrainingState.update(running, doneAt + 30_000_000_000L);
		ClientTrainingState.hideHud();
		ClientTrainingState.clear();
		check(ClientTrainingState.visibleHudStatus(doneAt + 31_000_000_000L).equals(TrainingPackets.Status.HIDDEN),
			"Clear resets status");
		check(!ClientTrainingState.isHudHidden(), "Clear resets dismiss flag");
	}

	private static void expectProtocolError(Checked action) throws Exception {
		expectReason(ReasonCode.SERVICE_PROTOCOL_ERROR, action);
	}

	private static void expectReason(ReasonCode expected, Checked action) throws Exception {
		try {
			action.run();
			throw new AssertionError("Expected " + expected);
		} catch (ServiceException e) {
			check(e.reasonCode() == expected, "Expected " + expected + ", got " + e.reasonCode());
		}
	}

	private static void check(boolean condition, String message) {
		assertions++;
		if (!condition) {
			throw new AssertionError("TrainingStatusTests failed: " + message);
		}
	}

	@FunctionalInterface
	private interface Checked {
		void run() throws Exception;
	}
}
