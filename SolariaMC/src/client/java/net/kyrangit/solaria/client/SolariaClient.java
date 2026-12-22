package net.kyrangit.solaria.client;

import com.mojang.blaze3d.platform.InputConstants;
import com.mojang.brigadier.CommandDispatcher;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.command.v2.ClientCommandRegistrationCallback;
import net.fabricmc.fabric.api.client.command.v2.ClientCommands;
import net.fabricmc.fabric.api.client.command.v2.FabricClientCommandSource;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.keymapping.v1.KeyMappingHelper;
import net.fabricmc.fabric.api.client.networking.v1.ClientPlayConnectionEvents;
import net.fabricmc.fabric.api.client.networking.v1.ClientPlayNetworking;
import net.fabricmc.fabric.api.client.rendering.v1.hud.HudElementRegistry;
import net.fabricmc.fabric.api.client.rendering.v1.hud.VanillaHudElements;
import net.kyrangit.solaria.SolariaMod;
import net.kyrangit.solaria.client.manual.ClientManualState;
import net.kyrangit.solaria.client.manual.ManualScreen;
import net.kyrangit.solaria.client.training.ClientTrainingState;
import net.kyrangit.solaria.client.training.TrainingHudOverlay;
import net.kyrangit.solaria.manual.ManualPackets;
import net.kyrangit.solaria.training.TrainingPackets;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.input.KeyEvent;
import net.minecraft.network.chat.Component;
import org.lwjgl.glfw.GLFW;

/** Client-only entrypoint; future HTTP and UI code must stay in this source set. */
public final class SolariaClient implements ClientModInitializer {
	public static final String MANUAL_KEY_NAME = "key.solariamod.manual";

	private static KeyMapping manualKey;

	public static KeyMapping manualKey() {
		return manualKey;
	}

	public static boolean isManualKey(KeyEvent event) {
		return manualKey != null && event != null && manualKey.matches(event);
	}

	/**
	 * Registers client-side Solaria commands. Exposed as a static helper so automated
	 * command-coverage tests can register and inspect the live client Brigadier tree.
	 */
	public static void registerClientCommands(CommandDispatcher<FabricClientCommandSource> dispatcher) {
		dispatcher.register(ClientCommands.literal("solariascan").executes(context -> {
			ScannerClientBridge.requestOpen();
			context.getSource().sendFeedback(Component.translatable("solaria.scan.command.opening"));
			return 1;
		}));
		dispatcher.register(ClientCommands.literal("solariatraining")
			.then(ClientCommands.literal("hide").executes(context -> {
				ClientTrainingState.hideHud();
				context.getSource().sendFeedback(Component.translatable(
					"solaria.training.command.hidden",
					Component.keybind(MANUAL_KEY_NAME)
				));
				return 1;
			}))
			.then(ClientCommands.literal("show").executes(context -> {
				ClientTrainingState.showHud();
				context.getSource().sendFeedback(Component.translatable("solaria.training.command.shown"));
				return 1;
			})));
	}

	@Override
	public void onInitializeClient() {
		SolariaMod.config();
		// Install the scanner and manual request/open bridges. Both are thread-safe
		// and only touch Minecraft.setScreen on the client tick thread.
		ScannerClientBridge.install();
		ManualClientBridge.install();

		KeyMapping.Category solariaCategory = KeyMapping.Category.register(SolariaMod.id("solaria"));
		manualKey = KeyMappingHelper.registerKeyMapping(new KeyMapping(
			MANUAL_KEY_NAME,
			InputConstants.Type.KEYSYM,
			GLFW.GLFW_KEY_M,
			solariaCategory
		));

		ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.scan.ScanPackets.Result.TYPE, (packet, context) -> {
				if (context.client().screen instanceof ScannerScreen scanner) scanner.receiveResult(packet);
			});
		ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.quiz.QuizPackets.Question.TYPE, (packet, context) -> {
				QuizScreen quiz;
				if (context.client().screen instanceof QuizScreen open) {
					quiz = open;
				} else {
					quiz = new QuizScreen();
					context.client().setScreen(quiz);
				}
				quiz.receive(packet);
			});
		ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.quiz.QuizPackets.Feedback.TYPE, (packet, context) -> {
				if (context.client().screen instanceof QuizScreen quiz) quiz.receive(packet);
			});
		ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.quiz.QuizPackets.Result.TYPE, (packet, context) -> {
				if (context.client().screen instanceof QuizScreen quiz) quiz.receive(packet);
			});
		ClientPlayNetworking.registerGlobalReceiver(
			TrainingPackets.Status.TYPE, (packet, context) -> ClientTrainingState.update(packet));
		ClientPlayNetworking.registerGlobalReceiver(
			ManualPackets.STATE_TYPE, (packet, context) -> ClientManualState.apply(packet));
		ClientPlayConnectionEvents.DISCONNECT.register((handler, client) -> {
			ClientTrainingState.clear();
			ClientManualState.reset();
			ManualClientBridge.clearPending();
		});
		ClientTickEvents.END_CLIENT_TICK.register(client -> {
			while (manualKey != null && manualKey.consumeClick()) {
				if (client.player != null && client.screen == null) {
					client.setScreen(new ManualScreen());
				}
			}
			ClientManualState.tickAutoOpen(client);
		});
		HudElementRegistry.attachElementBefore(
			VanillaHudElements.CHAT,
			SolariaMod.id("training_status"),
			TrainingHudOverlay::extractRenderState
		);
		// Client-side /solariascan and /solariatraining commands: registered on the client so
		// each player's own client opens their own screen or toggles their own HUD.
		ClientCommandRegistrationCallback.EVENT.register((dispatcher, buildContext) ->
			registerClientCommands(dispatcher));
	}
}

