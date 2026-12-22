package net.kyrangit.solaria.manual;

import com.mojang.serialization.Codec;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import net.fabricmc.fabric.api.attachment.v1.AttachmentRegistry;
import net.fabricmc.fabric.api.attachment.v1.AttachmentType;
import net.fabricmc.fabric.api.entity.event.v1.ServerEntityLevelChangeEvents;
import net.fabricmc.fabric.api.entity.event.v1.ServerPlayerEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerLifecycleEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerTickEvents;
import net.fabricmc.fabric.api.networking.v1.ServerPlayConnectionEvents;
import net.fabricmc.fabric.api.networking.v1.ServerPlayNetworking;
import net.kyrangit.solaria.SolariaMod;
import net.kyrangit.solaria.config.ConfigManager;
import net.kyrangit.solaria.dimension.LessonReturn;
import net.kyrangit.solaria.intro.IntroHub;
import net.kyrangit.solaria.item.SolariaItems;
import net.kyrangit.solaria.quiz.QuizServer;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.permissions.Permission;
import net.minecraft.server.permissions.PermissionLevel;
import net.minecraft.world.item.ItemStack;

/**
 * Host-side synchronization for the in-game Solaria Manual.
 *
 * <p>Tracks first-join auto-open per player per world and pushes authoritative state updates
 * (teacher permission, star chart, completed quizzes, return anchor, intro toggle, lowEffects).
 */
public final class ManualSync {
	private static final Map<UUID, Boolean> LAST_TEACHER = new ConcurrentHashMap<>();

	/** Lazy holder keeps pure manual tests usable without Fabric's attachment mixins. */
	public static final class Data {
		public static final AttachmentType<Boolean> MANUAL_SEEN = AttachmentRegistry.create(
			SolariaMod.id("manual_seen"),
			b -> b.persistent(Codec.BOOL).copyOnDeath()
		);
		public static final AttachmentType<Boolean> MANUAL_ITEM_GIVEN = AttachmentRegistry.create(
			SolariaMod.id("manual_item_given"),
			b -> b.persistent(Codec.BOOL).copyOnDeath()
		);

		private Data() {
		}
	}

	/** Outcome of evaluating whether a joining player should receive the first-join manual item. */
	public enum FirstJoinItemAction {
		/** Grant one manual item and mark {@link Data#MANUAL_ITEM_GIVEN}. */
		GRANT_AND_MARK,
		/** Player already carries a manual item: skip adding another, just mark {@link Data#MANUAL_ITEM_GIVEN}. */
		MARK_ONLY,
		/** Already granted before: do nothing so dropping/storing never duplicates the item. */
		SKIP
	}

	private ManualSync() {
	}

	/** Pure, idempotent decision rule for first-join manual item granting. */
	public static FirstJoinItemAction decideFirstJoinItemGrant(boolean alreadyGiven, boolean alreadyHasItem) {
		if (alreadyGiven) {
			return FirstJoinItemAction.SKIP;
		}
		return alreadyHasItem ? FirstJoinItemAction.MARK_ONLY : FirstJoinItemAction.GRANT_AND_MARK;
	}

	/**
	 * Returns true when an inventory has a free main/hotbar slot. Checked before calling
	 * {@code Inventory.add(...)} because Creative mode's {@code hasInfiniteMaterials()}
	 * silently consumes the stack and returns {@code true} when full instead of allowing a drop fallback.
	 */
	public static boolean shouldAddToInventory(int freeSlot) {
		return freeSlot >= 0;
	}

	public static void install() {
		var unusedSeen = Data.MANUAL_SEEN;
		var unusedItemGiven = Data.MANUAL_ITEM_GIVEN;
		ServerEntityLevelChangeEvents.AFTER_PLAYER_CHANGE_LEVEL.register(
			(player, origin, destination) -> sync(player, false)
		);
		ServerPlayerEvents.AFTER_RESPAWN.register(
			(oldPlayer, newPlayer, alive) -> sync(newPlayer, false)
		);
		ServerPlayConnectionEvents.DISCONNECT.register(
			(handler, server) -> LAST_TEACHER.remove(handler.getPlayer().getUUID())
		);
		ServerLifecycleEvents.SERVER_STOPPING.register(server -> LAST_TEACHER.clear());
		ServerTickEvents.END_SERVER_TICK.register(server -> {
			if (server.overworld().getGameTime() % 20 != 0) return;
			for (ServerPlayer player : List.copyOf(server.getPlayerList().getPlayers())) {
				boolean teacher = isTeacher(player);
				Boolean previous = LAST_TEACHER.get(player.getUUID());
				if (previous != null && previous != teacher) {
					sync(player, false);
				} else if (previous == null && ServerPlayNetworking.canSend(player, ManualPackets.STATE_TYPE)) {
					syncInitialState(player);
				}
			}
		});
	}

	public static boolean isTeacher(CommandSourceStack source, ConfigManager config) {
		int level = config.current().teacherPermissionLevel();
		return source.permissions().hasPermission(new Permission.HasCommandLevel(PermissionLevel.byId(level)));
	}

	public static boolean isTeacher(ServerPlayer player) {
		return isTeacher(player.createCommandSourceStack(), SolariaMod.config());
	}

	/**
	 * Called at the end of {@link IntroHub}'s next-tick deferred join pass so {@code placeNewPlayer},
	 * {@code initInventoryMenu}, and any automatic Academy teleport have all completed before the
	 * first-join manual item grant and state sync run.
	 */
	public static void onPlayerJoinAfterIntro(ServerPlayer player) {
		if (player == null || player.hasDisconnected()) return;
		grantFirstJoinManualItem(player);
		if (!ServerPlayNetworking.canSend(player, ManualPackets.STATE_TYPE)) return;
		syncInitialState(player);
	}

	private static void syncInitialState(ServerPlayer player) {
		boolean seen = player.getAttachedOrElse(Data.MANUAL_SEEN, false);
		if (!seen) {
			player.setAttached(Data.MANUAL_SEEN, true);
			sync(player, true);
		} else {
			sync(player, false);
		}
	}

	private static boolean hasManualItem(ServerPlayer player) {
		return player.getInventory().contains(stack -> !stack.isEmpty() && stack.is(SolariaItems.MANUAL))
			|| (!player.getOffhandItem().isEmpty() && player.getOffhandItem().is(SolariaItems.MANUAL))
			|| (!player.containerMenu.getCarried().isEmpty() && player.containerMenu.getCarried().is(SolariaItems.MANUAL));
	}

	private static void grantFirstJoinManualItem(ServerPlayer player) {
		boolean alreadyGiven = player.getAttachedOrElse(Data.MANUAL_ITEM_GIVEN, false);
		boolean alreadyHasItem = hasManualItem(player);
		FirstJoinItemAction action = decideFirstJoinItemGrant(alreadyGiven, alreadyHasItem);
		if (action == FirstJoinItemAction.SKIP) {
			return;
		}
		if (action == FirstJoinItemAction.GRANT_AND_MARK) {
			ItemStack manualStack = new ItemStack(SolariaItems.MANUAL);
			boolean added = shouldAddToInventory(player.getInventory().getFreeSlot())
				&& player.getInventory().add(manualStack);
			if (!added) {
				player.drop(new ItemStack(SolariaItems.MANUAL), false);
			}
			player.getInventory().setChanged();
			player.inventoryMenu.broadcastChanges();
			player.inventoryMenu.sendAllDataToRemote();
			if (player.containerMenu != player.inventoryMenu) {
				player.containerMenu.broadcastChanges();
			}
		}
		player.setAttached(Data.MANUAL_ITEM_GIVEN, true);
	}

	public static void sync(ServerPlayer player, boolean autoOpen) {
		if (player == null || player.hasDisconnected()) return;
		if (!ServerPlayNetworking.canSend(player, ManualPackets.STATE_TYPE)) return;
		MinecraftServer server = player.level().getServer();
		boolean teacher = isTeacher(player);
		int starChartMask = IntroHub.starChart(player);
		int quizzedMask = QuizServer.quizzedMask(player);
		boolean hasReturnAnchor = player.getAttached(LessonReturn.Attachment.ANCHOR) != null;
		boolean introEnabled = IntroHub.introEnabled(server);
		boolean lowEffects = SolariaMod.config().current().lowEffects();
		LAST_TEACHER.put(player.getUUID(), teacher);
		ServerPlayNetworking.send(player, new ManualPackets.State(
			teacher,
			starChartMask,
			quizzedMask,
			hasReturnAnchor,
			introEnabled,
			lowEffects,
			autoOpen
		));
	}

	public static void syncAll(MinecraftServer server) {
		if (server == null) return;
		for (ServerPlayer player : List.copyOf(server.getPlayerList().getPlayers())) {
			sync(player, false);
		}
	}
}
