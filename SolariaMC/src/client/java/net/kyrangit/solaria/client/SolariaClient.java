package net.kyrangit.solaria.client;

import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.command.v2.ClientCommandRegistrationCallback;
import net.fabricmc.fabric.api.client.command.v2.ClientCommands;
import net.fabricmc.fabric.api.client.networking.v1.ClientPlayConnectionEvents;
import net.fabricmc.fabric.api.client.rendering.v1.hud.HudElementRegistry;
import net.fabricmc.fabric.api.client.rendering.v1.hud.VanillaHudElements;
import net.kyrangit.solaria.SolariaMod;
import net.kyrangit.solaria.client.training.ClientTrainingState;
import net.kyrangit.solaria.client.training.TrainingHudOverlay;
import net.kyrangit.solaria.training.TrainingPackets;
import net.minecraft.network.chat.Component;

/** Client-only entrypoint; future HTTP and UI code must stay in this source set. */
public final class SolariaClient implements ClientModInitializer {
	@Override
	public void onInitializeClient() {
		SolariaMod.config();
		// Install the scanner request/open bridge. The bridge is thread-safe
		// and only touches Minecraft.setScreen on the client tick thread.
		ScannerClientBridge.install();
		net.fabricmc.fabric.api.client.networking.v1.ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.scan.ScanPackets.Result.TYPE, (packet, context) -> {
				if (context.client().screen instanceof ScannerScreen scanner) scanner.receiveResult(packet);
			});
		net.fabricmc.fabric.api.client.networking.v1.ClientPlayNetworking.registerGlobalReceiver(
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
		net.fabricmc.fabric.api.client.networking.v1.ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.quiz.QuizPackets.Feedback.TYPE, (packet, context) -> {
				if (context.client().screen instanceof QuizScreen quiz) quiz.receive(packet);
			});
		net.fabricmc.fabric.api.client.networking.v1.ClientPlayNetworking.registerGlobalReceiver(
			net.kyrangit.solaria.quiz.QuizPackets.Result.TYPE, (packet, context) -> {
				if (context.client().screen instanceof QuizScreen quiz) quiz.receive(packet);
			});
		net.fabricmc.fabric.api.client.networking.v1.ClientPlayNetworking.registerGlobalReceiver(
			TrainingPackets.Status.TYPE, (packet, context) -> ClientTrainingState.update(packet));
		ClientPlayConnectionEvents.DISCONNECT.register((handler, client) -> ClientTrainingState.clear());
		HudElementRegistry.attachElementBefore(
			VanillaHudElements.CHAT,
			SolariaMod.id("training_status"),
			TrainingHudOverlay::extractRenderState
		);
		// Client-side /solariascan command: lets students open the camera UI
		// without having the item in hand. Registered on the client so each
		// player's own client opens their own screen (not the host's).
		ClientCommandRegistrationCallback.EVENT.register((dispatcher, buildContext) -> {
			dispatcher.register(ClientCommands.literal("solariascan").executes(context -> {
				ScannerClientBridge.requestOpen();
				context.getSource().sendFeedback(Component.translatable("solaria.scan.command.opening"));
				return 1;
			}));
			dispatcher.register(ClientCommands.literal("solariatraining")
				.then(ClientCommands.literal("hide").executes(context -> {
					ClientTrainingState.hideHud();
					context.getSource().sendFeedback(Component.translatable("solaria.training.command.hidden"));
					return 1;
				}))
				.then(ClientCommands.literal("show").executes(context -> {
					ClientTrainingState.showHud();
					context.getSource().sendFeedback(Component.translatable("solaria.training.command.shown"));
					return 1;
				})));
		});
	}
}

