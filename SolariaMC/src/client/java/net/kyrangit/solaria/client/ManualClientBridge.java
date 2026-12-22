package net.kyrangit.solaria.client;

import java.util.concurrent.atomic.AtomicBoolean;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.kyrangit.solaria.client.manual.ClientManualState;
import net.kyrangit.solaria.client.manual.ManualScreen;
import net.minecraft.client.Minecraft;

/**
 * Client-side bridge from the common {@code ManualItem} to the Minecraft client thread.
 *
 * <p>Uses a thread-safe one-shot flag drained on {@link ClientTickEvents#END_CLIENT_TICK}
 * so {@link Minecraft#setScreen} is always called safely on the client thread. Invoked
 * reflectively by {@code ManualItem} so common code never imports client-only types.
 */
public final class ManualClientBridge {
	private static final AtomicBoolean OPEN_REQUESTED = new AtomicBoolean(false);

	private ManualClientBridge() {
	}

	/** Called by {@code ManualItem}. Thread-safe. */
	public static void requestOpen() {
		OPEN_REQUESTED.set(true);
	}

	/** Clears any pending open request (for example, on server disconnect). */
	public static void clearPending() {
		OPEN_REQUESTED.set(false);
	}

	/**
	 * Installs the client tick hook that opens {@link ManualScreen} when requested.
	 * Call once from the client entrypoint.
	 */
	public static void install() {
		ClientTickEvents.END_CLIENT_TICK.register(ManualClientBridge::onClientTick);
	}

	private static void onClientTick(Minecraft client) {
		if (!OPEN_REQUESTED.compareAndSet(true, false)) {
			return;
		}
		if (client.player == null || client.screen != null) {
			return;
		}
		ClientManualState.markAutoOpenConsumed();
		client.setScreen(new ManualScreen());
	}
}
