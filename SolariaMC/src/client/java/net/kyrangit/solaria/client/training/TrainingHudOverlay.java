package net.kyrangit.solaria.client.training;

import net.kyrangit.solaria.client.QuizScreen;
import net.kyrangit.solaria.client.ScannerMenuScreen;
import net.kyrangit.solaria.client.ScannerScreen;
import net.kyrangit.solaria.client.manual.ManualScreen;
import net.kyrangit.solaria.client.ui.SolariaUiKit;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics;
import net.kyrangit.solaria.training.TrainingPackets;
import net.kyrangit.solaria.training.TrainingStatus;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.network.chat.Component;
import net.minecraft.world.effect.MobEffectInstance;

/**
 * Classroom-friendly, non-intrusive top-right HUD pill showing live AI training progress
 * without blocking center crosshair, flight view, hotbar, boss bar, titles, or chat.
 */
public final class TrainingHudOverlay {
	private TrainingHudOverlay() {
	}

	public static void extractRenderState(GuiGraphicsExtractor g, DeltaTracker delta) {
		Minecraft mc = Minecraft.getInstance();
		if (mc.player == null || mc.options.hideGui) {
			return;
		}
		if (mc.getDebugOverlay().showDebugScreen()) {
			return;
		}
		if (mc.screen instanceof ScannerScreen || mc.screen instanceof ScannerMenuScreen
			|| mc.screen instanceof QuizScreen || mc.screen instanceof ManualScreen) {
			return;
		}
		TrainingPackets.Status status = ClientTrainingState.visibleHudStatus(System.nanoTime());
		TrainingStatus.Mode mode = status.parsedMode();
		if (mode == TrainingStatus.Mode.HIDDEN) {
			return;
		}

		boolean running = mode == TrainingStatus.Mode.RUNNING;
		int mobEffectRows = countVisibleEffectRows(mc.player);
		UiLayoutMetrics.TrainingHudLayout layout = UiLayoutMetrics.TrainingHudLayout.compute(
			g.guiWidth(), g.guiHeight(), running, mobEffectRows
		);
		drawCard(g, mc.font, layout, status, mode);
	}

	private static int countVisibleEffectRows(LocalPlayer player) {
		boolean anyVisible = false;
		boolean anyHarmful = false;
		for (MobEffectInstance effect : player.getActiveEffects()) {
			if (!effect.showIcon()) {
				continue;
			}
			anyVisible = true;
			if (!effect.getEffect().value().isBeneficial()) {
				anyHarmful = true;
			}
		}
		if (!anyVisible) {
			return 0;
		}
		return anyHarmful ? 2 : 1;
	}

	private static void drawCard(
		GuiGraphicsExtractor g,
		Font font,
		UiLayoutMetrics.TrainingHudLayout layout,
		TrainingPackets.Status status,
		TrainingStatus.Mode mode
	) {
		UiLayoutMetrics.Rect panel = layout.panel();
		int x = panel.x();
		int y = panel.y();
		int x2 = panel.right();
		int y2 = panel.bottom();

		// Ambient shadow + chamfered ceramic-slate pill matching SolariaUiKit.
		g.fill(x + 1, y + 1, x2 + 1, y2 + 1, 0x45050912);
		g.fill(x + 1, y, x2 - 1, y2, SolariaUiKit.PANEL_OUTLINE);
		g.fill(x, y + 1, x2, y2 - 1, SolariaUiKit.PANEL_OUTLINE);
		g.fill(x + 1, y + 1, x2 - 1, y2 - 1, SolariaUiKit.PANEL_BG);
		g.fill(x + 1, y + 1, x2 - 2, y + 2, SolariaUiKit.PANEL_BEVEL_HI);
		g.fill(x + 1, y + 1, x + 2, y2 - 2, SolariaUiKit.PANEL_BEVEL_HI);
		g.fill(x + 2, y2 - 2, x2 - 1, y2 - 1, SolariaUiKit.PANEL_BEVEL_SH);
		g.fill(x2 - 2, y + 2, x2 - 1, y2 - 1, SolariaUiKit.PANEL_BEVEL_SH);

		int dotColor = switch (mode) {
			case RUNNING -> SolariaUiKit.DOT_CYAN;
			case COMPLETED -> SolariaUiKit.DOT_GREEN;
			case FAILED -> SolariaUiKit.DOT_AMBER;
			case HIDDEN -> SolariaUiKit.DOT_IDLE;
		};

		if (mode == TrainingStatus.Mode.RUNNING) {
			g.fill(layout.dotX(), layout.dotY(), layout.dotX() + 4, layout.dotY() + 4, dotColor);

			String counter = status.totalEpochs() > 0
				? Component.translatable("solaria.training.hud.epoch_counter", status.epoch(), status.totalEpochs()).getString()
				: status.progressPercent() + "%";
			int counterW = font.width(counter);
			int counterX = x2 - 6 - counterW;
			g.text(font, counter, counterX, layout.headerY(), SolariaUiKit.TEXT_MUTED, false);

			int maxTitleW = Math.max(24, counterX - layout.textX() - 4);
			String title = SolariaUiKit.clipText(
				font, Component.translatable("solaria.training.hud.running").getString(), maxTitleW
			);
			g.text(font, title, layout.textX(), layout.headerY(), SolariaUiKit.TEXT_DARK, false);

			String phaseText = Component.translatable(TrainingStatus.plainPhaseLabelKey(status.phase())).getString();
			String detail = status.accuracyPercent() >= 0
				? phaseText + " \u00b7 " + Component.translatable("solaria.training.hud.accuracy", status.accuracyPercent()).getString()
				: phaseText;
			String clippedDetail = SolariaUiKit.clipText(font, detail, panel.width() - 12);
			g.text(font, clippedDetail, x + 6, layout.detailY(), SolariaUiKit.TEXT_MUTED, false);

			SolariaUiKit.drawProgressBar(g, layout.progressBar(), status.progressPercent() / 100.0f);
			return;
		}

		if (mode == TrainingStatus.Mode.COMPLETED) {
			boolean hasAcc = status.accuracyPercent() >= 0;
			int headerY = hasAcc ? layout.headerY() : y + 8;
			int dotY = headerY + 2;
			g.fill(layout.dotX(), dotY, layout.dotX() + 4, dotY + 4, dotColor);
			String completedKey = status.modelReady()
				? "solaria.training.hud.completed"
				: "solaria.training.hud.completed_demo";
			String header = SolariaUiKit.clipText(
				font, Component.translatable(completedKey).getString(), panel.width() - 19
			);
			g.text(font, header, layout.textX(), headerY, SolariaUiKit.TEXT_DARK, false);
			if (hasAcc) {
				String acc = SolariaUiKit.clipText(
					font, Component.translatable("solaria.training.hud.accuracy_full", status.accuracyPercent()).getString(),
					panel.width() - 12
				);
				g.text(font, acc, x + 6, layout.detailY(), SolariaUiKit.TEXT_MUTED, false);
			}
			return;
		}

		// FAILED / CANCELLED: calm amber notice, single centered line.
		int headerY = y + 8;
		int dotY = headerY + 2;
		g.fill(layout.dotX(), dotY, layout.dotX() + 4, dotY + 4, dotColor);
		String stopped = SolariaUiKit.clipText(
			font, Component.translatable("solaria.training.hud.failed").getString(), panel.width() - 19
		);
		g.text(font, stopped, layout.textX(), headerY, SolariaUiKit.TEXT_DARK, false);
	}
}
