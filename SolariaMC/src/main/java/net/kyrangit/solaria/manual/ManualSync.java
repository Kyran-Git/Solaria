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
import net.kyrangit.solaria.quiz.QuizServer;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.permissions.Permission;
import net.minecraft.server.permissions.PermissionLevel;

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

		private Data() {
		}
	}

	private ManualSync() {
	}

	public static void install() {
		var unused = Data.MANUAL_SEEN;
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
					LAST_TEACHER.put(player.getUUID(), teacher);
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
	 * Called at the end of {@link IntroHub}'s deferred join task so any automatic Academy
	 * teleport has already completed before the first-join manual auto-open signal is sent.
	 */
	public static void onPlayerJoinAfterIntro(ServerPlayer player) {
		if (player == null || player.hasDisconnected()) return;
		if (!ServerPlayNetworking.canSend(player, ManualPackets.STATE_TYPE)) return;
		boolean seen = player.getAttachedOrElse(Data.MANUAL_SEEN, false);
		if (!seen) {
			player.setAttached(Data.MANUAL_SEEN, true);
			sync(player, true);
		} else {
			sync(player, false);
		}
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
