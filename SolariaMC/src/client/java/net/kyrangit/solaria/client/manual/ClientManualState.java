package net.kyrangit.solaria.client.manual;

import net.kyrangit.solaria.blueprint.AstronomyClass;
import net.kyrangit.solaria.dimension.SolariaDimensions;
import net.kyrangit.solaria.intro.IntroHub;
import net.kyrangit.solaria.item.SolariaItems;
import net.kyrangit.solaria.manual.ManualPackets;
import net.kyrangit.solaria.manual.ManualStateModel;
import net.minecraft.client.Minecraft;
import net.minecraft.client.player.LocalPlayer;

/**
 * Client-side cache for the latest host-synced {@link ManualPackets.State} and
 * first-join auto-open settle scheduler.
 */
public final class ClientManualState {
	private static final int AUTO_OPEN_SETTLE_TICKS = 10;
	private static final ManualPackets.State DEFAULT = new ManualPackets.State(
		false, 0, 0, false, false, false, false
	);

	private static ManualPackets.State state = DEFAULT;
	private static boolean autoOpenPending;
	private static boolean autoOpenConsumed;
	private static int autoOpenDelayTicks;

	private ClientManualState() {
	}

	/** Stores the latest host state and arms the one-shot first-join auto-open timer if requested. */
	public static synchronized void apply(ManualPackets.State incoming) {
		state = incoming == null ? DEFAULT : incoming;
		if (state.autoOpen() && !autoOpenConsumed) {
			autoOpenPending = true;
			autoOpenDelayTicks = AUTO_OPEN_SETTLE_TICKS;
		}
	}

	public static synchronized ManualPackets.State current() {
		return state;
	}

	/** Clears any pending first-join auto-open once the manual has been opened manually or automatically. */
	public static synchronized void markAutoOpenConsumed() {
		autoOpenPending = false;
		autoOpenConsumed = true;
		autoOpenDelayTicks = 0;
	}

	/** Clears all cached server state and session flags on disconnect. */
	public static synchronized void reset() {
		state = DEFAULT;
		autoOpenPending = false;
		autoOpenConsumed = false;
		autoOpenDelayTicks = 0;
	}

	/**
	 * Advances the first-join auto-open settle countdown on the client tick thread.
	 * Waits until the player is in-world with no screen open for {@value #AUTO_OPEN_SETTLE_TICKS}
	 * consecutive ticks so IntroHub's Academy teleport and join transitions never get interrupted.
	 */
	public static void tickAutoOpen(Minecraft client) {
		if (client == null) {
			return;
		}
		boolean shouldOpen = false;
		synchronized (ClientManualState.class) {
			if (!autoOpenPending) {
				return;
			}
			if (client.player == null || client.screen != null) {
				autoOpenDelayTicks = AUTO_OPEN_SETTLE_TICKS;
				return;
			}
			if (autoOpenDelayTicks > 0) {
				autoOpenDelayTicks--;
			}
			if (autoOpenDelayTicks <= 0) {
				autoOpenPending = false;
				autoOpenConsumed = true;
				shouldOpen = true;
			}
		}
		if (shouldOpen) {
			client.setScreen(new ManualScreen());
		}
	}

	/** Builds a live {@link ManualStateModel.Snapshot} combining player state and host-synced fields. */
	public static ManualStateModel.Snapshot snapshot(Minecraft client) {
		ManualPackets.State synced = current();
		LocalPlayer player = client == null ? null : client.player;

		boolean enrolled = player != null && IntroHub.enrolled(player);
		int orbitMask = player != null ? IntroHub.orbit(player) : 0;
		boolean hasScanner = hasScannerItem(player);
		boolean inHub = player != null && player.level().dimension().equals(IntroHub.DIMENSION);
		String currentPlanetId = null;
		if (player != null) {
			AstronomyClass body = SolariaDimensions.classFromDimensionId(
				player.level().dimension().identifier().toString()
			);
			if (body != null) {
				currentPlanetId = body.id();
			}
		}

		return new ManualStateModel.Snapshot(
			enrolled,
			orbitMask,
			hasScanner,
			inHub,
			currentPlanetId,
			synced.starChartMask(),
			synced.quizzedMask(),
			synced.hasReturnAnchor(),
			synced.teacher(),
			synced.introEnabled(),
			synced.lowEffects()
		);
	}

	private static boolean hasScannerItem(LocalPlayer player) {
		if (player == null) {
			return false;
		}
		var inventory = player.getInventory();
		int size = inventory.getContainerSize();
		for (int i = 0; i < size; i++) {
			if (inventory.getItem(i).is(SolariaItems.SCANNER)) {
				return true;
			}
		}
		return false;
	}
}
